"""Joint paper-space planning of native linear dimensions and two-segment callouts."""
from _common import read_json as _read_json
import argparse
import json
import math
from pathlib import Path

from dimension_layout import _build_candidates, _box, _num, _seq, check_readback
from sheet_solver import solve


def choices(req, text_height, arrow, elbow_gap):
    if not isinstance(req, dict) or set(req) != {'id', 'text', 'text_width', 'routes'}:
        raise ValueError('expected callout id, text, text_width and routes')
    if not isinstance(req['text'], str) or not req['text'].strip() or '\n' in req['text']:
        raise ValueError('expected a nonempty single line label')
    width = _num(req['text_width'], 'text_width')
    if width <= 0:
        raise ValueError('nonpositive label width')
    for rank, item in enumerate(_seq(req['routes'], 'routes')):
        x, y, bx, by, signed = [_num(z, 'route') for z in _seq(item, 'route', 5)]
        if abs(signed) < width or math.dist([x,y], [bx,by]) <= arrow or abs(y-by) < .1:
            continue
        cx = bx + signed/2
        # Native callout uses a bottom-centre attachment and a 1.0/1.4 mm gap.
        text_box = [cx-width/2, by+elbow_gap, cx+width/2, by+elbow_gap+text_height+.6]
        segments = [[x,y,bx,by], [bx,by,bx+signed,by]]
        from shapely.geometry import LineString, box
        if LineString([(x,y), (bx,by)]).intersects(box(*text_box)):
            continue
        yield dict(id=req['id'], rank=rank, text=req['text'], tip=[x,y], bend=[bx,by],
                   shelf=signed, text_box=text_box, segments=segments)


def plan(frame, obstacles, requests, callouts, *, gap=.8, budget=20000, compact=True, views=()):
    if type(compact) is not bool:
        raise ValueError('compact must be boolean')
    txt, arrow, extra, space, elbow = (2.5,2.5,2.,.8,1.) if compact else (3.5,3.,2.5,1.,1.4)
    frame = _box(frame, 'frame')
    from shapely.geometry import LineString, box
    from shapely.ops import unary_union
    view_zones = [box(*_box(v, 'view')) for v in views]
    groups, table = {}, {}
    def add(key, cand, heads):
        seg = cand['segments'][1 if 'bend' in cand else 0]
        mark = unary_union([LineString([seg[:2],seg[2:]]), box(*cand['text_box'])])
        if any(mark.intersects(v) or mark.distance(v) < gap for v in view_zones):
            return
        groups[key].append(dict(segments=cand['segments'], boxes=[cand['text_box'], *heads]))
        table[key].append(cand)
    for typ, rows in (('dim', requests), ('callout', callouts)):
        for req in _seq(rows, typ):
            key = req.get('id') if isinstance(req, dict) else None
            if not isinstance(key, str) or not key.strip() or key in groups:
                raise ValueError('empty or duplicate annotation id')
            groups[key], table[key] = [], []
            if typ == 'dim':
                _, ds = _build_candidates(req, frame, (), gap, space, extra, arrow)
                if req['text_size'][1] < txt:
                    raise ValueError('undersized text envelope')
                for d in ds:
                    cand = dict(id=key, loc=d.loc, text_box=list(d.tbox), segments=d.raw_segs, rank=d.rank)
                    add(key, cand, d.sboxes[3:])
            else:
                for cand in choices(req, txt, arrow, elbow):
                    x, y = cand['tip']
                    dx, dy = (v-u for u,v in zip(cand['tip'], cand['bend']))
                    k = arrow / math.hypot(dx, dy)
                    a, b = x+k*dx, y+k*dy
                    r = arrow/6
                    add(key, cand, [[min(x,a-r),min(y,b-r),max(x,a+r),max(y,b+r)]])
    origins = {r['id']: {tuple(r['a']), tuple(r['b'])} for r in requests}
    res = solve(groups, frame, obstacles, gap=gap, budget=budget, extension_origins=origins)
    chosen = res['chosen']
    res['placements'] = [table[q['id']][chosen[q['id']]] for q in requests] if chosen else []
    res['callouts'] = [table[q['id']][chosen[q['id']]] for q in callouts] if chosen else []
    return res


def draw_sheet(draw, frame, obstacles, requests, callouts, scale_denom=1, *, gap=.8, budget=20000, views=()):
    """No entity is created on search failure. Use only a fresh working document."""
    if _num(scale_denom, 'scale') <= 0:
        raise ValueError('bad scale')
    reserved = list(obstacles) + list(getattr(draw, '_section_keepouts', ()))
    res = plan(frame, reserved, requests, callouts, gap=gap, budget=budget, compact=draw.a4_compact, views=views)
    if res['status'] != 'OK':
        return res
    for req, p in zip(requests, res['placements'], strict=True):
        entity = draw.dim_linear(req['a'], req['b'], p['loc'], scale_denom, vertical=req['vertical'])
        p['handle'] = str(entity.Handle)
    for p in res['callouts']:
        first = draw.ms.Count
        draw.callout(p['tip'], p['bend'], p['text'], abs(p['shelf']), 1 if p['shelf'] > 0 else -1)
        p['handles'] = [str(draw.ms.Item(i).Handle) for i in range(first, draw.ms.Count)]
    return res


def readback(entities, requests, result, scale_denom=1):
    if result.get('status') != 'OK':
        raise ValueError('layout incomplete')
    issues = check_readback(entities, requests, result, scale_denom) if requests else []
    lookup = {}
    for ent in entities:
        tags = dict(ent['tags'])
        lookup.setdefault(tags.get(5), []).append((ent['kind'], tags))
    used = set()
    for item in result['callouts']:
        ids = item.get('handles', [])
        if len(set(ids)) != 4 or len(ids) != 4 or any(h in used or len(lookup.get(h, [])) != 1 for h in ids):
            issues.append(item['id'] + ': missing or repeated handle')
            continue
        used.update(ids)
        entries = [lookup[h][0] for h in ids]
        if [k for k,t in entries] != ['LINE', 'SOLID', 'LINE', 'MTEXT']:
            issues.append(item['id'] + ': wrong leader geometry')
            continue
        def point(t, n):
            return [float(t.get(n, 'nan')),float(t.get(n+10, 'nan'))]
        a, head, b, text = [t for k,t in entries]
        p, q = item['tip'], item['bend']
        tail = [q[0]+item['shelf'], q[1]]
        expected = [(a,10,p),(a,11,q),(b,10,q),(b,11,tail),(head,10,p)]
        if any(not math.dist(point(t,i), v) <= 1e-5 for t,i,v in expected):
            issues.append(item['id'] + ': displaced leader')
        # The filled triangle must extend back along the leader; prevent tip-only passes.
        ax, ay = point(head,11)
        bx, by = point(head,12)
        length = math.dist(p,q)
        ux, uy = (q[0]-p[0])/length, (q[1]-p[1])/length
        size = float(text.get(40,0))
        arrow = {2.5:2.5,3.5:3.0}.get(size)
        if arrow is None or not (math.dist([(ax+bx)/2,(ay+by)/2],
                 [p[0]+ux*arrow,p[1]+uy*arrow]) < 1e-5
                 and abs(math.hypot(ax-bx,ay-by)-arrow/3) < 1e-5
                 and abs((ax-bx)*ux+(ay-by)*uy) < 1e-5
                 and math.dist(point(head,13),[bx,by]) < 1e-5):
            issues.append(item['id'] + ': wrong arrow')
        x, y = point(text,10)
        l, bottom, r, top = item['text_box']
        if not (abs(x-(l+r)/2) < 1e-5 and abs(y-bottom)<1e-5 and int(text.get(71,0))==8
                and all(int(t.get(60,0))==0 for _,t in entries)):
            issues.append(item['id'] + ': text anchor or visibility mismatch')
        if item['text'].replace('%%c','Φ') != text.get(1,'').replace('%%c','Φ').replace('Ø','Φ').replace('⌀','Φ'):
            issues.append(item['id'] + ': changed label')
    return issues


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('input', type=Path)
    try:
        out = plan(**_read_json(cli.parse_args().input))
    except (ValueError, TypeError, OSError) as exc:
        cli.error(str(exc))
    print(json.dumps(out, ensure_ascii=False, indent=2, allow_nan=False))
    raise SystemExit(int(out['status'] != 'OK'))
