"""Compare front bores and first-angle plan against each other and a separate design key.
Scope: two rectangular views, normal circular through or flat-bottom blind bores.
"""
from _common import read_json as _read_json, drawing_no
import argparse
import json
import math
from pathlib import Path
from collections import defaultdict
from shapely.geometry import LineString, Polygon
from sheet_scan import get, xy, vertices, discover, audit

EPS = .01


def close(a, b):
    return len(a) == len(b) and all(abs(x-y) <= EPS for x, y in zip(a, b))


def number(x):
    if type(x) not in (float, int) or not math.isfinite(x):
        raise ValueError("finite number required")
    return x


def design(key):
    front, top = key["views"]
    x, y, right, up = map(number, front)
    l, bottom, r, back = map(number, top)
    if not (number(key["scale"]) > 0 and x < right and bottom < back < y < up and
            close((x, right), (l, r)) and key["bores"]):
        raise ValueError("need two aligned first-angle rectangular views and bores")
    last = x
    for u, v, radius, end, label in key["bores"]:
        for n in (u, v, radius, end):
            number(n)
        if not (radius > EPS and last+EPS < u-radius < u+radius < right and
                y < v-radius < v+radius < up and bottom+EPS < end <= back):
            raise ValueError("invalid or overlapping plan projections")
        last = u+radius
    return front, top


def traces(parsed):
    tables, entities = parsed
    _, _, title, _ = discover(entities)
    layers = {get(t, 2):dict(t) for t in (a['tags'] for a in tables['LAYER'])}
    data = defaultdict(list)
    for e in entities:
        t, k = e["tags"], e["kind"]
        tag = get(t, 8)
        h = get(t, 5)
        layer = tag[:2]
        if layer not in ("01", "03", "04"):
            continue
        if layer == '04' and k == 'LINE' and title.covers(LineString([xy(t),xy(t,11)])):
            continue
        info = layers[tag]
        lt = get(t, 6, 'BYLAYER').upper()
        if lt == 'BYLAYER':
            lt = info[6].upper()
        expected = {'01':'CONTINUOUS','03':'HIDDEN2','04':'CENTER2'}[layer]
        if (lt != expected or int(info[70]) & 1 or int(info[62]) < 0 or int(info.get(290,1)) == 0
                or any(int(get(t, n, 0)) for n in (60, 67))
                or any(abs(float(get(t, n, 0))) > 1e-8 for n in (30,31,38,210,220))
                or float(get(t,230,1)) != 1):
            data["invalid"].append((h, "visibility, linetype or plane"))
            continue
        if (layer, k) == ("01", "LWPOLYLINE"):
            pts = vertices(t)
            if len(pts)==5 and pts[0]==pts[-1] and not any(i==42 and float(v) for i,v in t):
                p = Polygon(pts)
                if p.is_valid and p.equals(p.envelope):
                    data["boxes"].append((h, p.bounds))
                    continue
        if (layer, k) == ("01", "CIRCLE"):
            data["circles"].append((h, (*xy(t), float(get(t, 40)))))
        elif k == 'LINE' and layer in ('03', '04'):
            a, b = xy(t), xy(t,11)
            data['walls' if layer=='03' else 'axes'].append((h, (*a,*b)))
        else:
            data["invalid"].append((h, "unsupported "+tag+" "+k))
    return data


def compare(data, key):
    front, top = design(key)
    bottom, back = top[1], top[3]
    issues, links = [], []
    def fail(group, reason, **detail):
        issues.append(dict(group=group, reason=reason, **detail))
    for h, why in data.get('invalid', []):
        fail("projection", why, handle=h)
    def match(group, rows, expected, name, line=False):
        for i, (handle, actual) in enumerate(rows):
            if close(expected, actual) or (line and close(expected, actual[2:]+actual[:2])):
                rows.pop(i)
                return handle
        fail(group, name, expected=expected)
        return None
    boxes = list(data.get('boxes', []))
    for rect, view in ((front, 'front'), (top, 'top')):
        match("outline", boxes, rect, view)
    circles = sorted(data.get('circles', []), key=lambda t:t[1][0])
    axes = list(data.get('axes', []))
    walls = list(data.get('walls', []))
    for index, (xx, yy, radius, end, _) in enumerate(key["bores"], 1):
        tag = 'hole'+str(index)
        found = next((i for i,(_,p) in enumerate(circles) if close((xx, yy, radius), p)), None)
        if found is None:
            fail("outline", tag+" mouth", expected=[xx,yy,radius])
            # Still check the other view against the independent key.
            h, (x, y, r) = None, (xx, yy, radius)
        else:
            h, (x, y, r) = circles.pop(found)
        def segment(group, values, why):
            return match("projection", group, tuple(values), tag+" "+why, True)
        sides = [segment(walls, (u,bottom,u,end), side) for u,side in
                 ((x-r, "left wall"), (x+r, "right wall"))]
        if end < back-EPS:
            sides.append(segment(walls, (x-r,end,x+r,end), "blind end"))
        axis = [segment(axes, (x-r-3,y,x+r+3,y), "front horizontal axis"),
                segment(axes, (x,y-r-3,x,y+r+3), "front vertical axis"),
                segment(axes, (x,bottom-3,x,end+3), "plan axis")]
        links.append(dict(hole=index, mouth=h, walls=sides, axes=axis,
                          type='through' if end>=back-EPS else 'blind',
                          depth_mm=(end-bottom)/key['scale']))
    for rows, kind in ((boxes,'box'), (circles,'circle'), (walls,'wall'), (axes,'axis')):
        for h, a in rows:
            fail("outline" if kind in ("circle","box") else "projection", "extra "+kind,
                 handle=h, actual=a)
    return dict(status="REVIEW" if issues else "MATCH_PAIRED", links=links, issues=issues)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("drawing", type=Path)
    p.add_argument("key", type=Path)
    p.add_argument("code")
    a = p.parse_args()
    try:
        key, = [k for k in _read_json(a.key) if k['code']==a.code]
        from sheet_scan import recognize
        if recognize(a.drawing,need_pdf=False)[0]["drawing_no"]!=drawing_no(a.code):
            raise ValueError("drawing number differs from design")
        result = compare(traces(audit.parse_dxf(a.drawing)), key)
    except (ValueError, TypeError, KeyError, OSError, IndexError) as err:
        p.error(str(err))
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    raise SystemExit(int(bool(result["issues"])))

