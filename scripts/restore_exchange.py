"""Restore an exchanged disk drawing on an isolated copy. Never approve the drawing."""
import argparse
from contextlib import contextmanager
import json
import math
from pathlib import Path
import shutil
import time

from _common import require, sha
from drawing_fonts import BUILTINS, SHX, TTF, verify_style
from exchange_check import compare, sheet, EPS


@contextmanager
def opened(app, path):
    require(not app.Visible, "dedicated hidden session required")
    time.sleep(1.5)
    doc = app.Documents.Open(str(path), True)
    time.sleep(2)
    require(doc.ReadOnly and Path(doc.FullName).resolve() == path, "wrong readback document")
    try:
        require(Path(app.ActiveDocument.FullName).resolve() == path, "active document changed")
        doc.Regen(1)
        yield doc
    finally:
        doc.Close(False)


def save_new(doc, target, kind):
    require(not target.exists() and not target.is_symlink(), "output collision")
    doc.SaveAs(str(target), kind)
    require(target.is_file() and Path(doc.FullName).resolve() == target, "save failed")


def dimensions(doc, plan):
    objects = {}
    for e in doc.ModelSpace:
        if "Dim" not in e.ObjectName:
            continue
        item = plan[e.Handle]
        kind = "AcDbDiametricDimension" if item["diameter"] else "AcDbRotatedDimension"
        require(e.Handle not in objects and e.ObjectName == kind and e.TextStyle == "GB_FS"
                and e.StyleName == "GB_DIM" and not e.TextSuffix
                and abs(e.LinearScaleFactor-1) < EPS and abs(e.TextHeight-3.5) < EPS
                and math.dist(e.TextPosition, (*item["position"], 0)) < EPS,
                "unqualified dimension or placement")
        objects[e.Handle] = e
    require(objects.keys() == plan.keys(), "dimension handles changed")
    return objects


def check(doc, plan, spec):
    verify_style(doc.TextStyles.Item("GB_FS"), spec)
    measured = {}
    for handle, e in dimensions(doc, plan).items():
        item = plan[handle]
        value = float(e.Measurement)
        require(abs(value-item["value"]) < EPS and e.TextOverride == item["new"]
                and e.TextPrefix == (spec.diameter if item["diameter"] else ""),
                "measurement, prefix or field mismatch")
        measured[handle] = value
    return measured


def apply_plan(doc, plan, spec, font):
    objects = dimensions(doc, plan)
    style = doc.TextStyles.Item("GB_FS")
    for handle, e in objects.items():
        require(e.TextOverride == plan[handle]["old"], "unexpected override")
    if spec.name == TTF and not font[0]:
        style.SetFont(spec.family, False, False, 134, 49)
    verify_style(style, spec)
    for handle, e in objects.items():
        item = plan[handle]
        if item["new"] != item["old"]:
            e.TextOverride = item["new"]
        if item["diameter"]:
            e.TextPrefix = spec.diameter
        e.Update()
    doc.Regen(1)
    return check(doc, plan, spec)


def prepare_shx(doc, plan):
    """An explicit, transient SHX run prevents the exporter changing × to ASCII x."""
    check(doc, plan, BUILTINS[SHX])
    for handle, e in dimensions(doc, plan).items():
        item = plan[handle]
        if item["group"]:
            item["new"] = item["old"].replace("×", r"{\fgbenor.shx;×}")
            e.TextOverride = item["new"]
            e.Update()
    doc.Regen(1)
    check(doc, plan, BUILTINS[SHX])


def restore(reference, returned, out, profile, reference_sha256, *, suffix="", prepare=False):
    """Use a trusted pre-exchange DXF. Output only after matching the actual DWG."""
    import cad_session
    ref, src = Path(reference).resolve(strict=True), Path(returned).resolve(strict=True)
    out = Path(out).resolve()
    require(ref.suffix.lower() == ".dxf" and src.suffix.lower() == ".dwg"
            and sha(ref) == reference_sha256 and not out.exists(), "check reference hash and paths")
    require(not prepare or (profile == SHX and not suffix), "prepare only a canonical SHX drawing")
    source = sheet(ref, profile, True)
    compare(source, source, profile, final=True)
    digest = sha(src)
    spec = BUILTINS[profile]
    copy, raw = out/"input.dwg", out/"before.dxf"
    stem = "transfer" if prepare else "candidate"
    result, exported = out/(stem+".dwg"), out/(stem+".dxf")
    with cad_session.session(out) as (app, report):
        with copy.open("xb") as stream, src.open("rb") as incoming:
            shutil.copyfileobj(incoming, stream)
        require(sha(copy) == digest, "changed input")
        with opened(app, copy) as doc:
            save_new(doc, raw, 65)
        before = sheet(raw, profile, prepare)
        plan = compare(source, before, profile, suffix=suffix, final=prepare)
        require(sha(copy) == digest, "changed working copy")
        with opened(app, copy) as doc:
            if prepare:
                prepare_shx(doc, plan["dimensions"])
            else:
                apply_plan(doc, plan["dimensions"], spec, plan["font"])
            save_new(doc, result, 64)
        saved = sha(result)
        with opened(app, result) as doc:
            values = check(doc, plan["dimensions"], spec)
            save_new(doc, exported, 65)
        after = sheet(exported, profile, True)
        if prepare:
            # Check both the literal transfer field and the generated label
            # before comparing the remaining fields to the original.
            import copy as _copy
            normalized = _copy.deepcopy(after)
            for row in normalized[1].values():
                item = plan["dimensions"][row["handle"]]
                if item["group"]:
                    require(row["override"] == item["new"] and
                            row["label"] == item["new"].replace("<>", "%%c"+format(item["value"], "g")),
                            "transfer run did not survive")
                    row["override"] = item["old"]
                    row["label"] = row["label"].replace(r"{\fgbenor.shx;×}", "×")
            compare(source, normalized, profile, final=True)
        else:
            compare(source, after, profile, suffix=suffix, final=True)
        require(sha(copy) == sha(src) == digest and sha(result) == saved and sha(ref) == reference_sha256,
                "changed source or candidate")
        evidence = dict(status="REVIEW", scope="EXCHANGE_FIELDS_ONLY", fields_verified=True,
                        profile=profile, prepare=prepare, before=plan, font_after=after[2], reopened=values,
                        cache_before={e["handle"]:e["cache"] for e in before[1].values()},
                        reference_sha256=reference_sha256, input_sha256=digest,
                        files={p.name:sha(p) for p in (raw, result, exported)})
        report["sheets"].append(evidence)
    with (out/"exchange.json").open("x", encoding="utf8") as f:
        json.dump(evidence, f, ensure_ascii=False, indent=2, allow_nan=False)
    return evidence


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("reference", "returned", "out"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--profile", choices=BUILTINS, required=True)
    parser.add_argument("--reference-sha256", required=True)
    parser.add_argument("--prepare", action="store_true", help="create an intermediate SHX exchange copy")
    parser.add_argument("--suffix", default="")
    print(json.dumps(restore(**vars(parser.parse_args())), ensure_ascii=False))
