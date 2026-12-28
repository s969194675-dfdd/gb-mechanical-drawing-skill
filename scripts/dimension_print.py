"""Pair unlabeled print paths with native linear dimension blocks, in paper mm."""
from collections import Counter
from itertools import permutations
import math
import re

from drawing_profile import parse_layer_table
from plate_intent import EPS, _close, _dimension_ink, _pt, _unique, _visible
from print_coverage import Ink, PT

LAYER = "07_尺寸标注"
PLOT = .08
BLACK = (0., 0., 0.)


def _matches(points, expected):
    return any(all(math.dist(p,q) <= PLOT for p,q in zip(order, expected, strict=True))
               for order in permutations(points))


def _linear(e, block, style, layers):
    t = dict(e["tags"])
    if (int(t[70]) != 32 or float(t.get(50,0)) not in (0,90)
            or float(style.get(40,1)) != 1 or float(style.get(144,1)) != 1
            or float(style[41]) != 3 or 102 in t or 1001 in t
            or Counter(p["kind"] for p in block) != dict(LINE=3,SOLID=2,POINT=3,MTEXT=1)):
        return None
    axis = int(float(t.get(50,0)) == 90)
    a,b = _pt(t,13),_pt(t,14)
    if (not abs(float(t[42])-abs(b[axis]-a[axis])) <= EPS
            or abs(_pt(t,10)[axis]-b[axis]) > EPS):
        return None
    lines, solids, anchors = [], [], []
    if len({dict(part["tags"])[330] for part in block}) != 1:
        return None
    for part in [e,*block]:
        d = dict(part["tags"])
        _unique(part,{2,3,5,6,8,10,11,12,13,14,20,21,22,23,24,30,31,32,33,34,
                      42,50,60,62,67,70,210,220,230,330,370,420,440})
        if not all(abs(float(d.get(k,0))) <= EPS for k in range(30,35)):
            return None
        if part["kind"] == "POINT":
            if d[8] != "Defpoints":
                return None
            anchors.append(_pt(d,10))
            continue
        if (d[8] != LAYER or not _visible(d,layers) or d.get(6,"BYLAYER").upper()
                not in ("BYLAYER","CONTINUOUS") or int(d.get(370,-1)) not in (-1,25)
                or int(d.get(62,256)) not in (7,256) or 420 in d
                or int(d.get(440,16777216)) != 16777216):
            return None
        if part["kind"] == "LINE":
            lines.append([_pt(d,10),_pt(d,11)])
        elif part["kind"] == "SOLID":
            u,v,tip = (_pt(d,k) for k in (10,11,12))
            mid = [(x+y)/2 for x,y in zip(u,v)]
            if (abs(math.dist(u,v)-1)>EPS or abs(math.dist(mid,tip)-3)>EPS
                    or abs(mid[1-axis]-tip[1-axis])>EPS):
                return None
            solids.append((d[5],[u,v,tip]))
    if (not all(sum(_close(p,q) for q in anchors)==1 for p in (a,b,_pt(t,10)))
            or not _dimension_ink(block,t,layers,axis,a,b)):
        return None
    return lines,solids


def _printed(path, page, head):
    if (path.get("layer") or path.get("type") != ("fs" if head else "s")
            or path.get("dashes") != "[] 0" or path.get("color") != BLACK
            or path.get("stroke_opacity") != 1):
        return None
    if head:
        if path.get("width") != 0 or path.get("fill") != BLACK or path.get("fill_opacity") != 1:
            return None
    elif abs(path["width"]/PT-.25) > .01:
        return None
    parts = path["items"]
    if len(parts) != (3 if head else 1) or any(item[0]!="l" for item in parts):
        return None
    if head and not all(p[2]==q[1] for p,q in zip(parts,parts[1:]+parts[:1])):
        return None
    points = [p[1] for p in parts] if head else parts[0][1:]
    return [(p.x/PT,(page.rect.height-p.y)/PT) for p in points]


def _pair(lines, solids, strokes, triangles, fills, ink):
    rails = []
    for line in lines:
        hits = [i for i,pts in strokes.items() if _matches(pts,line)]
        if len(hits)!=1:
            return None
        if not ink.at(tuple((a+b)/2 for a,b in zip(*line)),.05):
            return None
        rails.extend(hits)
    if len(set(rails)) != 3:
        return None
    heads = []
    for handle, expected in solids:
        hits = [i for i,pts in triangles.items() if _matches(pts,expected)]
        if len(hits)!=1:
            return None
        idx = hits[0]
        if any(j!=idx and fills[idx].intersects(rect) for j,rect in fills.items()):
            return None
        pts = triangles[idx]
        widths = sorted(math.dist(pts[k-1],pts[k]) for k in range(3))
        if abs(widths[0]-1)>.05 or any(abs(x-math.hypot(3,.5))>.06 for x in widths[1:]):
            return None
        center = tuple(sum(v)/3 for v in zip(*pts))
        if not ink.at(center,.05):
            return None
        heads.append(dict(path_index=idx, solid=handle, tip_mm=expected[2], vertices_mm=pts))
    return dict(line_indices=rails,heads=heads)


def linear_heads(page, paths, unknown, norm):
    try:
        return _collect(page, paths, unknown, norm)
    except (KeyError, IndexError, TypeError, ValueError, ArithmeticError):
        # Incomplete native records must never remove a print warning.
        return []


def _collect(page, paths, unknown, norm):
    """No fallback on transformed sheets, shared definitions or ambiguous ownership."""
    if (page.rotation or norm.normalized or norm.space_mode!="model_1to1"
            or not norm.block_bases or any(e["kind"] in ("INSERT","SOLID","TRACE","HATCH")
                                           for e in norm.entities)):
        return []
    layers = parse_layer_table(norm.tables)
    layer = layers.get(LAYER,{})
    if layer.get("ltype")!="CONTINUOUS" or layer.get("lw")!=25:
        return []
    dims = [dict(e["tags"]) for e in norm.entities if e["kind"]=="DIMENSION"]
    if not dims or len(paths)*len(dims)>2_000_000:
        return []
    # The children agreeing among themselves is insufficient: they must
    # belong to the unique BLOCK_RECORD named by the parent dimension.
    records = {}
    for row in norm.tables["BLOCK_RECORD"]:
        _unique(row,{2,5})
        d = dict(row["tags"])
        name = d[2].upper()
        if row["kind"]!="BLOCK_RECORD" or name in records or not re.fullmatch(r"[1-9A-F][0-9A-F]*",d[5]):
            return []
        records[name] = d[5]
    if len(set(records.values())) != len(records):
        return []
    refs = Counter(d[2].upper() for d in dims)
    owners = Counter(dict(v[0]["tags"]).get(330) for v in norm.blocks.values() if v)
    for style in norm.tables["DIMSTYLE"]:
        _unique(style,{2,40,41,144})
    styles = {dict(e["tags"])[2]:dict(e["tags"]) for e in norm.tables["DIMSTYLE"]}
    if len(styles)!=len(norm.tables["DIMSTYLE"]):
        return []
    handles = [d[5] for d in dims]
    native_fills = {}
    for block in norm.blocks.values():
        for part in block:
            if part["kind"] == "SOLID":
                d = dict(part["tags"])
                handles.append(d[5])
                native_fills[d[5]] = [_pt(d,k) for k in (10,11,12)]
    if len(set(handles))!=len(handles) or len(native_fills)*len(unknown)>500_000:
        return []
    strokes = {i:q for i,p in enumerate(paths) if (q:=_printed(p,page,False))}
    triangles = {i:q for i in unknown if (q:=_printed(paths[i],page,True))}
    triangles = {i:q for i,q in triangles.items()
                 if sum(_matches(q,v) for v in native_fills.values()) == 1}
    if len(triangles)<2:
        return []
    fills = {i:p["rect"] for i,p in enumerate(paths) if p.get("fill") is not None}
    ink = Ink(page)
    results = []
    for e in norm.entities:
        if e["kind"]!="DIMENSION":
            continue
        t = dict(e["tags"])
        key = t[2]
        block = norm.blocks.get(key)
        if (not block or not re.fullmatch(r"\*D[0-9]+",key) or refs[key]!=1
                or norm.block_bases.get(key)!=(0.,0.) or key not in records
                or records[key]!=dict(block[0]["tags"])[330] or owners[records[key]]!=1):
            continue
        native = _linear(e,block,styles[t[3]],layers)
        if native:
            pair = _pair(*native,strokes,triangles,fills,ink)
            if pair:
                results.append(dict(dimension=t[5],block=key,block_record=records[key],**pair))
    def ids(row):
        return row["line_indices"]+[item["path_index"] for item in row["heads"]]
    uses = Counter(index for row in results for index in ids(row))
    return [row for row in results if all(uses[idx]==1 for idx in ids(row))]
