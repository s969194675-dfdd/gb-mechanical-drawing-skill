"""Paired A3 dimension-block audit. Never whitelist an anonymous block prefix."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

from _common import require, sha
from direct_diameter import graphic
from drawing_fonts import BUILTINS
from drawing_io import open_pdf, read_sheet
from exchange_check import compare, number, point, sheet
from exchange_print import inspect_page
from native_association import graph, objects_in
from plate_complete import _printed
from plate_intent import _unique

LAYER = "07_尺寸标注"


def check_headers(path, owners, names):
    counts = Counter()
    ids = Counter()
    uses = Counter()
    current = None
    for kind,tags in objects_in(path):
        t = dict(tags)
        if 5 in t and kind != "SECTION":
            ids[t[5]] += 1
        if kind in ("DIMENSION","INSERT"):
            uses[t[2].upper()] += 1
        if kind == "BLOCK":
            current = t[2].upper()
            if current in names:
                _unique(dict(tags=tags), {2,3,5,10,20,30,70,330})
                require(t[2] == t[3] == current and int(t[70]) == 1 and t[330] == owners[current]
                        and point(t,10) == (0,0) and float(t[30]) == 0 and not t.get(1),
                        "not an anonymous local definition")
                counts[current] += 1
        if kind == "ENDBLK":
            if current in names:
                require([v for k,v in tags if k == 330] == [owners[current]], "wrong end owner")
            current = None
    require(all(counts[n] == uses[n] == 1 for n in names), "missing or shared block")
    require(all(v == 1 for v in ids.values()), "duplicate file handle")


def signature(parts, owner):
    shapes = {name:Counter() for name in ("LINE","SOLID","POINT","MTEXT")}
    for e in parts:
        kind, tags = e["kind"], e["tags"]
        t = dict(tags)
        require(kind in shapes and t[5] and t[330] == owner, "unsupported part or wrong owner")
        _unique(e, {k for k,v in tags if k != 100})
        require(t[8] == ("Defpoints" if kind == "POINT" else LAYER)
                and not any(float(t.get(k,0)) for k in (60,67,30,31,32,33,210,220))
                and float(t.get(230,1)) == 1, "hidden or displaced component")
        # Retain width, color, linetype, transparency, glyph metrics and every
        # other non-identity tag. Ignore only serialization precision.
        data = tuple((k, number(v) if 10 <= k <= 59 else v.strip() if k in
                      (62,70,71,72,73,370,440) else v) for k,v in tags if k not in (5,330))
        shapes[kind][data] += 1
    require(sum(shapes["SOLID"].values()) == 2 and sum(shapes["MTEXT"].values()) == 1
            and sum(shapes["LINE"].values()) >= 3, "incomplete graphics")
    return shapes


def collect(path, pdf, truth, reference):
    (tables,entities), blocks, bases = read_sheet(path)
    owners = {}
    for row in tables["BLOCK_RECORD"]:
        _unique(row,{2,5})
        t = dict(row["tags"])
        name = t[2].upper()
        require(name not in owners and t[5] not in owners.values(), "duplicate block record")
        owners[name] = t[5]
    dims = {dict(e["tags"])[5]:e for e in entities if e["kind"] == "DIMENSION"}
    if any(sum(k == 330 for k,v in e["tags"]) > 1 for e in dims.values()):
        dims = graph(path,dims)
    layer, = [e for e in tables["LAYER"] if dict(e["tags"])[2] == LAYER]
    _unique(layer,{2,6,62,70,290,370})
    t = dict(layer["tags"])
    require(int(t[62]) == 7 and int(t[70]) == 0 and int(t.get(290,1)) == 1
            and int(t[370]) == 25 and t[6].upper() == "CONTINUOUS", "unexpected dimension layer")
    names = {d["block"] for d in truth[1].values()}
    check_headers(path, owners, names)
    contours = [s for k,l,s in truth[0].elements() if k == "CIRCLE" and l == "01_粗实线_轮廓"]
    with open_pdf(pdf) as doc:
        require(len(doc) == 1 and inspect_page(doc[0],contours)["status"] == "CLEAR_SCOPED",
                "print frame or contour failure")
        ink = graphic(pdf,doc)
        require(len(ink[0]) == 10, "unexpected printed arrow count")
        pixels = hashlib.sha256(doc[0].get_pixmap(dpi=300,alpha=False).samples).hexdigest()
    result = {}
    for key,row in truth[1].items():
        name = row["block"]
        e = dims[row["handle"]]
        _unique(e,{2,5,8,60,67,70,330,370,440})
        t = dict(e["tags"])
        require(re.fullmatch(r"\*D[0-9]+" if reference else r"\*[DX][0-9]+", name)
                and bases[name] == (0,0) and t[330] == owners["*MODEL_SPACE"]
                and int(t[70]) in (32,160,35,163), "unexpected dimension binding")
        parts = blocks[name]
        result[key] = (signature(parts, owners[name]), _printed(parts,*ink),
                       tuple(t.get(k) for k in (6,62,70,370,420,440)))
    return result,pixels


def audit(reference, returned, profile, reference_sha256, reference_pdf_sha256, suffix=""):
    ref, dst = Path(reference), Path(returned)
    paths = (ref,ref.with_suffix(".pdf"),dst,dst.with_suffix(".pdf"))
    hashes = list(map(sha,paths))
    require(ref.suffix.lower() == dst.suffix.lower() == ".dxf" and
            hashes[:2] == [reference_sha256,reference_pdf_sha256], "untrusted pair")
    src, actual = sheet(ref,profile,True), sheet(dst,profile,True)
    compare(src,src,profile,final=True)
    compare(src,actual,profile,final=True,suffix=suffix)
    original,pixels = collect(ref,paths[1],src,True)
    current,returned_pixels = collect(dst,paths[3],actual,False)
    results = []
    for k,(shapes,printed,pen) in original.items():
        other,other_printed,other_pen = current[k]
        require(printed, "unverified reference arrows or lines")
        issues = [name for name,v in shapes.items() if v != other[name]]
        if not other_printed:
            issues.append("PRINTED_GEOMETRY")
        if pen != other_pen:
            issues.append("DIMENSION_PROPERTIES")
        results.append(dict(source=src[1][k]["block"], returned=actual[1][k]["block"],
                            lines_and_heads_on_pdf=other_printed, differences=issues))
    require(hashes == list(map(sha,paths)), "input changed while checking")
    same = pixels == returned_pixels
    ok = same and all(not item["differences"] for item in results)
    return dict(scope="PAIRED_DIMENSION_BLOCKS_ONLY", status="CLEAR_SCOPED" if ok else "REVIEW",
                blocks=results, identical_page_at_300dpi=same, input_sha256=hashes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference")
    parser.add_argument("returned")
    parser.add_argument("--profile", choices=BUILTINS, required=True)
    parser.add_argument("--reference-sha256", required=True)
    parser.add_argument("--reference-pdf-sha256", required=True)
    parser.add_argument("--suffix", default="")
    try:
        result = audit(**vars(parser.parse_args()))
    except Exception as exc:
        result = dict(status="UNVERIFIED",reason=str(exc))
    print(json.dumps(result,ensure_ascii=False))
    raise SystemExit({"CLEAR_SCOPED":0,"REVIEW":1,"UNVERIFIED":2}[result["status"]])
