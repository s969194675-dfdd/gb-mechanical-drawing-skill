"""Native A3 round-sheet glyphs and verified PDF dimension-layer membership."""
from collections import Counter
import math
import re

import fitz

from dimension_print import LAYER, _matches, _printed
from plate_intent import _pt
from print_coverage import PT
from gb_spec import GB_DIAM
from drawing_fonts import SHX, TTF
from plate_intent import _unique


def template_profile(norm):
    """Recognize a native upright built-in style without fallback guesses."""
    rows = [e for e in norm.tables["STYLE"] if dict(e["tags"]).get(2)=="GB_FS"]
    if len(rows)!=1:
        return None
    from drawing_fonts import BUILTINS
    from lettering_check import style_matches
    for mode,spec in BUILTINS.items():
        if style_matches(rows[0],spec):
            return mode
    return None


def template_font(norm):
    return template_profile(norm) is not None


def separated(line):
    """Prove separation of both numeric runs along the same printed baseline."""
    left,sign,right = line["spans"]
    u,v = line["dir"]
    if (not re.fullmatch(r"[1-9]\d*×",left["text"])
            or not re.fullmatch(r"\d+(?:\.\d+)?",right["text"])
            or sign["text"]!="n" or sign.get("font")!="GDT"
            or any(s.get("font")!="FangSong" for s in (left,right))
            or any(s.get("alpha",255)!=255 for s in line["spans"])
            or not abs(math.hypot(u,v)-1)<1e-5):
        return False
    def extent(span):
        pts = [p.x*u+p.y*v for p in fitz.recover_quad(line["dir"],span)]
        return min(pts),max(pts)
    try:
        end = extent(left)[1]
        start = extent(right)[0]
        middle = sum(extent(sign))/2
    except (ValueError,TypeError,KeyError,ArithmeticError):
        return False
    return start-end>=.8*PT and end<middle<start


def _paths(paths):
    # Sequence numbers change when a layer is disabled.
    return Counter(repr(sorted((k,v) for k,v in p.items() if k!="seqno")) for p in paths)


def _toggle(doc,paths,ids):
    """Prove the missing paths belong to the dimension layer on an in-memory copy."""
    with fitz.open(stream=doc.tobytes(),filetype="pdf") as other:
        groups = other.get_ocgs()
        target, = [k for k,v in groups.items() if v["name"]==LAYER]
        if not all(v["on"] for v in groups.values()):
            return False
        baseline = _paths(paths)
        if _paths(other[0].get_drawings())!=baseline:
            return False
        def render(off):
            # Some bindings toggle the wrong UI entry. Address PDF objects
            # by xref and verify the reopened layer configuration instead.
            on = [k for k in groups if k not in off]
            other.set_layer(-1,basestate="ON",on=on,off=off)
            with fitz.open(stream=other.tobytes(),filetype="pdf") as probe:
                state = probe.get_layer(-1)
                if set(state.get("off",[]))!=set(off) or set(state.get("on",[]))!=set(on):
                    return None
                return _paths(probe[0].get_drawings())
        remaining = _paths([p for i,p in enumerate(paths) if i not in ids and p.get("layer")!=LAYER])
        return render([target])==remaining and render([])==baseline


def dimension_set(dims,plate):
    if not dims or len({d[2] for d in dims})!=len(dims):
        return False
    if plate in ("matrix","matrix_mixed"):
        count = 2 if plate=="matrix_mixed" else 1
        linear = len(dims)-count
        return (7<=linear<=11 and sorted(int(d[70]) & 15 for d in dims)==[0]*linear+[3]*count)
    if plate=="mixed":
        return (len(dims) in (8,9) and
                sorted(int(d[70]) & 15 for d in dims)==[0]*(len(dims)-2)+[3,3])
    if plate:
        return (6<=len(dims)<=8 and
                sorted(int(d[70]) & 15 for d in dims)==[0]*(len(dims)-1)+[3])
    return len(dims)<=5


def recover(doc,norm,*,plate=False):
    """Accept only a complete set of anonymous native lines and paired solid heads."""
    from drawing_io import pdf_paths
    page = doc[0]
    if page.rotation or norm.normalized or norm.space_mode!="model_1to1":
        return []
    paths = pdf_paths(page)
    missing = [i for i,p in enumerate(paths) if not p.get("layer") and p.get("type") in ("s","fs")]
    if not missing or len(missing)>64:
        return []
    dims = [dict(e["tags"]) for e in norm.entities if e["kind"]=="DIMENSION"]
    if not dimension_set(dims,plate):
        return []
    native = []
    for d in dims:
        block = norm.blocks[d[2]]
        if sum(p["kind"]=="SOLID" for p in block)!=2:
            return []
        for p in block:
            if p["kind"] not in ("LINE","SOLID"):
                continue
            t = dict(p["tags"])
            if t.get(8)!=LAYER:
                return []
            head = p["kind"]=="SOLID"
            native.append((head,[_pt(t,k) for k in ((10,11,12) if head else (10,11))]))
    # No borrowing an arrow or guessing a layer from a line weight.
    used = set()
    for i in missing:
        head = paths[i]["type"]=="fs"
        pts = _printed(paths[i],page,head)
        if not pts:
            return []
        hits = [j for j,(kind,target) in enumerate(native) if kind==head and _matches(pts,target)]
        if len(hits)!=1 or hits[0] in used:
            return []
        used.add(hits[0])
    if not _toggle(doc,paths,set(missing)):
        return []
    return missing


def confirm_layer(doc,norm,*,plate=False):
    """Return recorded indices only. Never edit the source PDF or its cached paths."""
    try:
        return recover(doc,norm,plate=plate)
    except (KeyError,ValueError,RuntimeError,TypeError,IndexError,ArithmeticError,AttributeError):
        return []


def glyph(entity,block,doc,mode=TTF):
    """Match the native prefix and the corresponding printed symbol."""
    if mode not in (SHX,TTF):
        return False
    _unique(entity,{1,70})
    t = dict(entity["tags"])
    labels = [p for p in block if p["kind"]=="MTEXT"]
    if len(labels)!=1:
        return False
    _unique(labels[0],{7})
    label = dict(labels[0]["tags"])
    if label.get(7)!="GB_FS":
        return False
    sign = "%%c" if mode==SHX else GB_DIAM
    token = re.fullmatch(r"([1-9]\d*×)?"+re.escape(sign)+r"(\d+(?:\.\d+)?)",label.get(1,""))
    if not token or not abs(float(label.get(40,0))-3.5)<1e-5:
        return False
    if int(t[70])&15==3:
        # XDATA override of DIMPOST (code 3), not a literal replacement.
        tags = entity["tags"]
        if ([v for c,v in tags if c==1001]!=["ACAD"]
                or [v for c,v in tags if c==1000]!=["DSTYLE",sign+"<>"]):
            return False
        if not any(c==1070 and int(v)==3 and tags[i+1][0]==1000 and tags[i+1][1]==sign+"<>"
                   for i,(c,v) in enumerate(tags[:-1])):
            return False
    elif t.get(1)!=sign+"<>":
        return False
    expected = ([("FangSong",token[1])] if token[1] else [])+[("GDT","n"),("FangSong",token[2])]
    page = doc[0]
    if page.rotation!=0:
        return False
    if mode==SHX:
        from shx_diameter import printed
        return printed(page,label)
    found = 0
    for obj in page.get_text("dict",flags=0)["blocks"]:
        for line in obj.get("lines",[]):
            x,y,u,v = line["bbox"]
            mid = ((x+u)/(2*PT),(page.rect.height-(y+v)/2)/PT)
            if math.dist(mid,_pt(label,10))<=1:
                if ([(s["font"],s["text"]) for s in line["spans"]]!=expected
                        or any(s.get("alpha",255)!=255 or s.get("color")!=0 for s in line["spans"])):
                    return False
                found += 1
    return found==1
