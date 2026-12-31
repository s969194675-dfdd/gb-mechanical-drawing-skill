"""Opt-in, copy-only association of three existing A3 disk diameters."""
import argparse
import json
import math
from pathlib import Path
import re
import shutil
import subprocess

from _common import require, sha
from drawing_fonts import BUILTINS, TTF
from drawing_io import iter_pairs, with_blocks
from exchange_check import compare, sheet, point, EPS

WINDOW = ["_.ZOOM", "_W", "0,0", "420,297", "_.REGEN"]


def handle(value):
    require(re.fullmatch("[1-9A-F][0-9A-F]{0,15}", value), "invalid handle")
    return value


def targets(path, mode):
    """Match visible circles by both endpoints. Never match by size alone."""
    source = sheet(path, mode, True)
    compare(source, source, mode, final=True)
    entities = with_blocks(path)[0][1]
    circles = [dict(e["tags"]) for e in entities if e["kind"] == "CIRCLE"
               and dict(e["tags"])[8] == "01_粗实线_轮廓"]
    result = {}
    for (kind, a, b, *_), row in source[1].items():
        if kind != 3:
            continue
        center = tuple((i+j)/2 for i,j in zip(a,b))
        hit, = [t for t in circles if math.dist(point(t,10),center) < EPS
                and abs(2*float(t[40])-row["value"]) < EPS]
        result[handle(row["handle"])] = dict(circle=handle(hit[5]), center=point(hit,10),
                                             diameter=row["value"])
    require(len(result) == len({t["circle"] for t in result.values()}) == 3,
            "three distinct circle references required")
    return source, result


def commands(mapping, probe=False):
    """Different scale factors expose accidental cross-associations."""
    rows = sorted(mapping.items(), key=lambda item: -item[1]["diameter"])
    lines = [] if probe else ["_.DIMASSOC", "2"]
    for (dim,t), angle, factor in zip(rows, (20,58,135), (1.02,1.05,1.1), strict=True):
        x,y = t["center"]
        if probe:
            lines.extend(["_.SCALE", f'(handent "{handle(t["circle"])}")', "", "_non",
                          f"{x:.8f},{y:.8f}", str(factor)])
        else:
            rad = math.radians(angle)
            radius = t["diameter"]/2
            pick = f"{x+radius*math.cos(rad):.9f},{y+radius*math.sin(rad):.9f}"
            lines.extend(WINDOW + ["_.DIMREASSOCIATE", f'(handent "{handle(dim)}")', "", pick])
    return lines + WINDOW


def objects_in(path):
    kind, tags = None, []
    for k,v in iter_pairs(path):
        if k == 0:
            if kind:
                yield kind, tags
            kind, tags = v, []
        else:
            tags.append((k,v))


def reactor(tags, link, owner, dictionary=None):
    head = [(5,dict(tags)[5])]
    if dictionary is not None:
        head += [(102,"{ACAD_XDICTIONARY"),(360,dictionary),(102,"}")]
    head += [(102,"{ACAD_REACTORS"),(330,link),(102,"}"),(330,owner)]
    rest = tags[len(head):]
    require(tags[:len(head)] == head and not any(k in (102,330,360) for k,v in rest),
            "ambiguous reactor or owner")
    return [(5,dict(tags)[5]),(330,owner)] + rest


def graph(path, dims):
    """Separate reactor 330 from the owner only with a matching native object graph."""
    records = {}
    model = []
    for kind,tags in objects_in(path):
        t = dict(tags)
        if kind == "BLOCK_RECORD" and t[2].upper() == "*MODEL_SPACE":
            model.append(t[5])
        if kind in ("CIRCLE","DIMENSION","DICTIONARY","DIMASSOC"):
            require(t[5] not in records, "ambiguous object id")
            records[t[5]] = kind,tags
    owner, = model
    clean = dict(dims)
    used = set()
    for key,e in dims.items():
        tags = e["tags"]
        t = dict(tags)
        if sum(k == 330 for k,v in tags) == 1:
            require(t[330] == owner and int(t[70]) & 15 == 0, "unexpected unlinked dimension")
            continue
        require(int(t[70]) & 15 == 3 and records[key] == ("DIMENSION",tags), "unexpected reactor")
        did = t[360]
        kind, dictionary = records[did]
        require(kind == "DICTIONARY" and [(k,v) for k,v in dictionary if k in (330,3,350,360)]
                == [(330,key),(3,"ACAD_DIMASSOC"),(360,dict(dictionary)[360])], "wrong dictionary")
        link = dict(dictionary)[360]
        kind, assoc = records[link]
        require(kind == "DIMASSOC" and link not in used
                and [v for k,v in assoc if k == 330] == [did,did,key]
                and [int(v) for k,v in assoc if k == 90] == [2], "wrong association")
        used.add(link)
        cid, = [v for k,v in assoc if k == 331]
        kind, circle = records[cid]
        require(kind == "CIRCLE" and dict(circle)[8] == "01_粗实线_轮廓", "wrong circle")
        reactor(circle, link, owner)
        a,b = point(t,10),point(t,15)
        mid = tuple((x+y)/2 for x,y in zip(a,b))
        require(math.dist(mid,point(dict(circle),10)) < EPS and
                abs(math.dist(a,b)-2*float(dict(circle)[40])) < EPS, "mismatched geometry")
        clean[key] = dict(e,tags=reactor(tags, link, owner, did))
    require(len(used) == 3 and used == {k for k,(kind,_) in records.items() if kind == "DIMASSOC"},
            "unexpected graph coverage")
    return clean




def verify_links(path, mapping, probe=False):
    records = []
    current = None
    for k,v in iter_pairs(path):
        if k == 0:
            current = [] if v == "DIMASSOC" else None
            if current is not None:
                records.append(current)
        elif current is not None:
            current.append((k,v))
    require(len(records) == len(mapping), "missing or extra association")
    links = {}
    for tags in records:
        pos = tags.index((100, "AcDbDimAssoc"))
        dim, = [v for k,v in tags[pos:] if k == 330]
        circle, = [v for k,v in tags if k == 331]
        require(dim not in links and mapping[dim]["circle"] == circle, "wrong circle reference")
        links[dim] = circle
    entities = with_blocks(path)[0][1]
    objects = {dict(e["tags"])[5]:e for e in entities}
    graph(path, {k:v for k,v in objects.items() if v["kind"] == "DIMENSION"})
    require(len(objects) == len(entities), "duplicate handles")
    checked = {}
    ordered = sorted(mapping.items(), key=lambda item: -item[1]["diameter"])
    for (dim,t), factor in zip(ordered, (1.02,1.05,1.1), strict=True):
        expected = t["diameter"] * (factor if probe else 1)
        e, c = objects[dim], objects[links[dim]]
        a, b = dict(e["tags"]), dict(c["tags"])
        mid = tuple((i+j)/2 for i,j in zip(point(a,10),point(a,15)))
        require(c["kind"] == "CIRCLE" and e["kind"] == "DIMENSION" and int(a[70]) & 15 == 3
                and math.dist(point(b,10), t["center"]) < EPS and math.dist(mid, t["center"]) < EPS
                and abs(float(b[40])*2-expected) < EPS and abs(float(a[42])-expected) < EPS
                and abs(math.dist(point(a,10),point(a,15))-expected) < EPS, "link test failed")
        checked[dim] = float(a[42])
    return checked


def unchanged(before, after):
    require(before[0] == after[0] and before[2] == after[2], "model or style changed")
    by_id = {v["handle"]:(k,v) for k,v in after[1].items()}
    for key, row in before[1].items():
        new, item = by_id[row["handle"]]
        require(key[0] == new[0] and key[-1] == new[-1]
                and all(math.dist(a,b) < EPS for a,b in zip(key[1:5],new[1:5]))
                and all(item[k] == row[k] for k in ("value","override","label")),
                "placement or dimension changed")


def refresh_ttf(src, dest, plan):
    """Recompose GDT runs with full AutoCAD metrics before proving the links."""
    import cad_session
    from restore_exchange import opened, save_new

    with cad_session.session(dest.parent/"metrics") as (app, report):
        with opened(app, src) as doc:
            for tag in plan:
                e = doc.HandleToObject(tag)
                require(e.ObjectName == "AcDbDiametricDimension" and e.TextStyle == "GB_FS"
                        and e.TextPrefix == BUILTINS[TTF].diameter, "unexpected GDT prefix")
                prefix = e.TextPrefix
                e.TextPrefix = ""
                e.TextPrefix = prefix
                e.Update()
            doc.Regen(1)
            save_new(doc,dest,64)


def associate(source, out, console, profile, source_sha256):
    """Trusted local DWG and Core Console only. The probe drawing is disposable."""
    source = Path(source).resolve(strict=True)
    exe = Path(console).resolve(strict=True)
    out = Path(out).resolve()
    require(exe.name.lower() == "accoreconsole.exe" and source.suffix.lower() == ".dwg"
            and sha(source) == source_sha256, "unexpected executable or drawing")
    require(re.fullmatch(r"[A-Za-z]:[\\/][A-Za-z0-9_./\\-]+", str(out)), "use a simple ASCII work path")
    out.mkdir(parents=True, exist_ok=False)

    def run(name, src, lines, export=False):
        dwg = out/(name+".dwg")
        dxf = dwg.with_suffix(".dxf")
        script = dwg.with_suffix(".scr")
        with dwg.open("xb") as dst, src.open("rb") as incoming:
            shutil.copyfileobj(incoming, dst)
        require(sha(dwg) == sha(src), "unstable source")
        if export:
            require(not dxf.exists(), "existing output")
            lines = lines + ["_.DXFOUT", str(dxf), "16"]
        with script.open("x", encoding="ascii") as stream:
            stream.write("\n".join(lines+["_.QSAVE","_.QUIT",""]))
        p = subprocess.run([str(exe),"/i",str(dwg),"/s",str(script)], cwd=out,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           creationflags=subprocess.CREATE_NO_WINDOW, timeout=120)
        with script.with_suffix(".log").open("xb") as stream:
            stream.write(p.stdout)
        require(p.returncode == 0 and (not export or dxf.is_file()), "Core Console failed")
        return dxf if export else dwg

    working = out/"input.dwg"
    with source.open("rb") as incoming, working.open("xb") as dst:
        shutil.copyfileobj(incoming, dst)
    require(sha(working) == source_sha256, "input copy changed")
    original = run("original", working, ["_.REGEN"], True)
    before, plan = targets(original, profile)
    require(sha(source) == source_sha256, "changed input drawing")
    candidate = run("intermediate" if profile == TTF else "candidate", working, commands(plan))
    if profile == TTF:
        refresh_ttf(candidate, out/"candidate.dwg", plan)
        candidate = out/"candidate.dwg"
    digest = sha(candidate)
    reopened = run("readback", candidate, ["_.REGEN"], True)
    after, _ = targets(reopened, profile)
    unchanged(before, after)
    base = verify_links(reopened, plan)
    probe = run("probe", candidate, commands(plan, True))
    changed = run("probe_readback", probe, ["_.REGEN"], True)
    measured = verify_links(changed, plan, True)
    require(sha(candidate) == digest and sha(source) == source_sha256, "drawing changed")
    result = dict(status="REVIEW", scope="THREE_DISK_DIAMETERS_ONLY", profile=profile,
                  links_verified=True, targets=plan, original=base, probe=measured,
                  source_sha256=source_sha256, files={p.name:sha(p) for p in
                  (candidate, original, reopened, probe, changed)})
    with (out/"association.json").open("x",encoding="utf8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("out")
    parser.add_argument("--console", required=True)
    parser.add_argument("--profile", choices=BUILTINS, required=True)
    parser.add_argument("--source-sha256", required=True)
    print(json.dumps(associate(**vars(parser.parse_args()))))
