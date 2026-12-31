"""Narrow exchange contract for native 1:1 A3 disk pairs. No CAD import."""
from collections import Counter
import math
import re

from _common import require
from drawing_fonts import BUILTINS, SHX, TTF
from drawing_io import with_blocks
from lettering_check import style_matches
from plate_intent import _unique

GDT_RETURN = r"{\fgdt|b0|i0|c134|p49;n}"
EPS = 1e-5


def number(v):
    x = float(v)
    require(math.isfinite(x), "non-finite coordinate")
    return round(x, 6)


def point(t, k):
    return number(t[k]), number(t[k+10])


def binding(tables, mode, strict):
    rows = tables["STYLE"]
    row, = [e for e in rows if dict(e["tags"]).get(2) == "GB_FS"]
    t = dict(row["tags"])
    require(t[5] and sum(dict(e["tags"]).get(5) == t[5] for e in rows) == 1, "ambiguous font")
    _unique(row, {70, 1071})
    require(int(t.get(70, 0)) == 0, "unexpected style flags")
    if mode == TTF:
        require(int(t.get(1071, 0)) == 34353, "unexpected font attributes")
    spec = BUILTINS[mode]
    if not style_matches(row, spec, require_family=True):
        require(not strict and mode == TTF and t.get(3) == "" and t.get(1000) in ("仿宋", "FangSong")
                and not t.get(4) and number(t[41]) == .707
                and all(float(t.get(k, 0)) == 0 for k in (40, 50, 71)), "unknown font substitution")
    style, = [e for e in tables["DIMSTYLE"] if dict(e["tags"]).get(2) == "GB_DIM"]
    _unique(style, {2, 140, 144, 147, 340})
    dim = dict(style["tags"])
    require(dim[340] == t[5] and float(dim[140]) == 3.5 and float(dim[147]) == 1
            and float(dim.get(144, 1)) == 1, "unexpected dimension style")
    return t[3], t.get(4, ""), t.get(1000, "")


def geometry(e):
    t = dict(e["tags"])
    kind = e["kind"]
    if kind != "LWPOLYLINE":
        _unique(e, {10, 20, 11, 21, 40})
    require(kind in ("LINE", "CIRCLE", "LWPOLYLINE", "MTEXT"), "unsupported model entity")
    if kind == "MTEXT":
        _unique(e, {1, 7, 10, 20, 40})
        require(t[7] == "GB_FS" and 3 not in t, "unsupported text")
        shape = (point(t, 10), number(t[40]), t[1])
    elif kind == "LWPOLYLINE":
        xs, ys = ([number(v) for c, v in e["tags"] if c == code] for code in (10, 20))
        require(len(xs) == len(ys) == int(t[90]) == 4 and int(t[70]) == 1 and
                all(float(v) == 0 for c, v in e["tags"] if c in (38, 42)), "expected flat rectangle")
        shape = tuple(zip(xs, ys))
    elif kind == "LINE":
        shape = (point(t, 10), point(t, 11))
    else:
        shape = (point(t, 10), number(t[40]))
    return kind, t[8], shape


def dimension(e, blocks):
    _unique(e, {1, 2, 3, 5, 10, 20, 11, 21, 13, 23, 14, 24, 15, 25, 42, 50, 70})
    t = dict(e["tags"])
    kind = int(t[70]) & 15
    require(kind in (0, 3) and t[3] == "GB_DIM" and t[8] == "07_尺寸标注", "wrong dimension")
    a, b = (point(t, k) for k in ((10, 15) if kind == 3 else (13, 14)))
    angle = number(t.get(50, 0))
    require(kind == 3 or angle in (0, 90), "unsupported projection")
    value = math.dist(a, b) if kind == 3 else abs(a[int(angle == 90)] - b[int(angle == 90)])
    require(value > 0 and abs(value-round(value, 2)) < EPS, "non-nominal dimension")
    label, = [q for q in blocks[t[2]] if q["kind"] in ("TEXT", "MTEXT")]
    _unique(label, {1, 7, 40})
    text = dict(label["tags"])
    require(label["kind"] == "MTEXT" and text[7] == "GB_FS" and float(text[40]) == 3.5
            and 3 not in text, "unexpected dimension text")
    key = (kind, a, b, point(t, 10), point(t, 11), angle)
    return key, dict(handle=t[5], block=t[2], value=round(value, 2), cache=float(t[42]),
                     override=t.get(1, ""), label=text[1])


def sheet(path, mode, strict):
    (tables, entities), blocks = with_blocks(path)
    font = binding(tables, mode, strict)
    shapes, dims, handles, used = Counter(), {}, set(), set()
    for e in entities:
        t = dict(e["tags"])
        if e["kind"] == "VIEWPORT" and int(t.get(67, 0)) == 1:
            continue
        require(t[5] and t[5] not in handles and int(t.get(67, 0)) == 0 and
                all(float(t.get(k, 0)) == 0 for k in (30, 31, 33, 34, 35, 60, 210, 220))
                and float(t.get(230, 1)) == 1, "non-planar, hidden or ambiguous entity")
        handles.add(t[5])
        if e["kind"] != "DIMENSION":
            shapes[geometry(e)] += 1
            continue
        key, item = dimension(e, blocks)
        require(key not in dims and item["block"] not in used, "duplicate dimension")
        used.add(item["block"])
        dims[key] = item
    require(len(dims) == 5 and sum(k[0] == 3 for k in dims) == 3, "expected five disk dimensions")
    validate_geometry(shapes, dims)
    return shapes, dims, font


def validate_geometry(shapes, dims):
    """Coincidence at this instant is not proof of a persistent CAD association."""
    outer = ((0,0), (420,0), (420,297), (0,297))
    inner = ((25,5), (415,5), (415,292), (25,292))
    require(shapes[("LWPOLYLINE","12_图框与标题栏_细",outer)] == 1
            and shapes[("LWPOLYLINE","11_图框与标题栏_粗",inner)] == 1, "A3 frame required")
    circles = [shape for kind,layer,shape in shapes.elements()
               if kind=="CIRCLE" and layer=="01_粗实线_轮廓"]
    for (kind,a,b,*_), row in dims.items():
        if kind != 3:
            continue
        mid = tuple((x+y)/2 for x,y in zip(a,b))
        require(sum(math.dist(mid,c)<EPS and abs(row["value"]-2*r)<EPS for c,r in circles)==1,
                "diameter does not match a unique visible circle")


def compare(source, returned, mode, *, suffix="", final=False):
    require(isinstance(suffix, str) and re.fullmatch("[A-Z0-9]{0,8}", suffix), "invalid group tag")
    shapes, dims, _ = source
    other, actual, font = returned
    require(shapes == other and dims.keys() == actual.keys(), "geometry, text or placement changed")
    sign = BUILTINS[mode].diameter
    alt = "%%C" if mode == SHX else GDT_RETURN
    plan = {}
    groups = pitches = 0
    for key, ref in dims.items():
        row = actual[key]
        val = ref["value"]
        require(abs(ref["cache"]-val) < EPS and val == row["value"], "untrusted source measurement")
        require(abs(row["cache"]-val) < EPS or (not final and row["cache"] == -1), "stale measurement")
        group = re.fullmatch(r"([1-9]\d*)×<>", ref["override"])
        diameter = key[0] == 3
        pitch = not diameter and ref["override"] == sign+"<>"
        groups += bool(group)
        pitches += pitch
        require((not group or diameter) and (group or pitch or not ref["override"]), "unknown override")
        count = group[1]+"×" if group else ""
        tag = suffix if group else ""
        symbol = sign if diameter or pitch else ""
        display = format(val, "g")
        require(ref["label"] == count+symbol+display, "inconsistent reference label")
        options = [count]
        if group and mode == SHX and not final:
            options.append(group[1]+"x")
        allowed = set()
        for prefix in options:
            for glyph in ([symbol, alt] if symbol and not final else [symbol]):
                field = prefix+"<>"+tag if group else glyph+"<>" if pitch else ""
                allowed.add((field, prefix+glyph+display+tag))
        # The two observed CAXA display blocks have a single substituted
        # run. Accept this as repair input only, never as final lettering.
        if group and mode == SHX and not final:
            for code in ("126", "149"):
                run = group[1]+r"{\fsimsun|b0|i0|c0|p"+code+";×}"
                allowed.add((count+"<>"+tag, run+"%%C"+display+tag))
        require((row["override"], row["label"]) in allowed, "unrecognized field or rendered label")
        plan[row["handle"]] = dict(old=row["override"], label_before=row["label"],
                                   new=ref["override"]+tag, value=val,
                                   diameter=diameter, position=key[4], group=bool(group))
    require(groups == pitches == 1 and len(plan) == 5, "missing or ambiguous group or pitch")
    return dict(font=font, dimensions=plan)
