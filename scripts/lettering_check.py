"""Compare native DXF style bindings to an explicit drawing-local request."""
import re
from _common import require
from drawing_fonts import resolve, roles, ROLE_STYLES
from gb_spec import GB_DIAM, GB_CBORE, GB_CSINK, GB_DEPTH
from plate_intent import _unique


def request(cfg):
    require(isinstance(cfg,dict) and "font_profile" in cfg and
            set(cfg)<={"font_profile","font_roles"}, "expected font_profile and optional font_roles")
    main = resolve(cfg["font_profile"])
    return {"GB_FS":main, **{ROLE_STYLES[k]:v for k,v in roles(cfg.get("font_roles")).items()}}


def style_matches(row,spec,*,require_family=False):
    _unique(row,{2,3,4,5,40,41,50,71,1000})
    t = dict(row["tags"])
    return (t.get(3,"").lower()==spec.primary and t.get(4,"").lower()==spec.big
            and abs(float(t.get(41,1))-spec.width)<1e-6 and float(t.get(40,0))==0
            and float(t.get(50,0))==0 and int(t.get(71,0))==0
            and t.get(1000,"" if require_family else spec.family).casefold()==spec.family.casefold())


def inspect(norm,cfg,*,collect_missing=False):
    """No PDF or CAD claims. Unexpected references cannot pass as default."""
    expected = request(cfg)
    issues,used = [],set()
    require(not norm.normalized and norm.space_mode=="model_1to1", "native model space required")
    styles = norm.tables["STYLE"]
    primary = None
    for name,spec in expected.items():
        rows = [e for e in styles if dict(e["tags"]).get(2)==name]
        if len(rows)!=1 or not style_matches(rows[0],spec,require_family=True):
            issues.append(("FONT_STYLE",name))
            continue
        handle = dict(rows[0]["tags"])[5]
        require(handle and sum(dict(e["tags"]).get(5)==handle for e in styles)==1,"ambiguous style")
        if name=="GB_FS":
            primary = handle
    dimstyles = {}
    for row in norm.tables["DIMSTYLE"]:
        _unique(row,{2,140,340})
        d = dict(row["tags"])
        require(d[2] not in dimstyles,"duplicate DIMSTYLE")
        dimstyles[d[2]] = d
    count = 0
    def check_text(item,dimension):
        nonlocal count
        _unique(item,{1,7,40})
        t = dict(item["tags"])
        style = t.get(7)
        if style not in expected or (dimension and style!="GB_FS"):
            issues.append(("FONT_REFERENCE",t.get(5)))
            return
        count += 1
        used.add(style)
        text = t.get(1,"")
        if not text or 3 in t:
            issues.append(("FONT_TEXT_UNSUPPORTED",t.get(5)))
        for token in (expected[style].diameter,GB_CBORE,GB_CSINK,GB_DEPTH):
            text = text.replace(token,"")
        if re.search(r"\\[fF]|%%[cC]|[ØφΦ⌀∅]|\\U\+(?:2205|2300)",text):
            issues.append(("FONT_INLINE",t.get(5)))
        height = expected[style].dimension if dimension else None
        if height and not abs(float(t[40])-height)<1e-5:
            issues.append(("FONT_HEIGHT",t.get(5)))
    for item in norm.entities:
        if item["kind"] in ("MTEXT","TEXT","ATTRIB","ATTDEF"):
            check_text(item,False)
        if item["kind"]=="INSERT":
            issues.append(("FONT_INSERT_UNSUPPORTED",dict(item["tags"]).get(5)))
        if item["kind"]!="DIMENSION":
            continue
        _unique(item,{2,3})
        t = dict(item["tags"])
        dim = dimstyles.get(t.get(3),{})
        if not primary or dim.get(340)!=primary:
            issues.append(("FONT_DIMSTYLE",t.get(5)))
        h = expected["GB_FS"].dimension
        if h and not abs(float(dim.get(140,0))-h)<1e-5:
            issues.append(("FONT_HEIGHT",t.get(5)))
        labels = [p for p in norm.blocks.get(t.get(2), ()) if p["kind"] in ("MTEXT","TEXT")]
        if not labels:
            require(collect_missing, "missing native labels")
            issues.append(("FONT_LABEL_MISSING", t.get(5)))
            continue
        for label in labels:
            check_text(label,True)
    if not count:
        require(collect_missing, "no text evidence")
        issues.append(("FONT_EVIDENCE_MISSING", "no text evidence"))
    for name in sorted(set(expected)-used):
        issues.append(("FONT_UNUSED",name))
    return dict(scope="DXF_STYLE_BINDINGS_ONLY",styles=sorted(used),labels=count,issues=issues)
