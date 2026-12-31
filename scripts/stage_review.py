"""Re-evaluate sources, CAD objects and prints from isolated, pinned practice jobs."""

from _common import read_json as _read_json, drawing_no
from pathlib import Path
import json
from step_views import require, sha
import sheet_scan as sc


def module(family):
    if family == "standard":
        import standard_forms as task
    elif family == "helical":
        import helical_review as task
    elif family == "overview":
        import large_layout as task
    else:
        raise ValueError("unknown family")
    return task


def preflight(job, *, drawing=False):
    spec = _read_json(job)
    for src in spec["sources"].values():
        path = (job.parent / src["file"]).resolve()
        require(sha(path) == src["sha256"], "changed input")
        if src["family"] in ("standard", "helical"):
            require(sha(path.with_suffix(".json")) == src["evidence"], "changed design data")
            if drawing:
                from thread_evidence import validate
                model = module(src["family"]).analyze(path)
                validate(model["thread"], model["measured"])
    return spec


def review(folder, code, path):
    data = json.loads((folder / (code + ".json")).read_text("utf8"))
    mod = module(data["family"])
    source = mod.analyze(path)
    source["family"] = data["family"]
    require(json.loads(json.dumps(source)) == data, "source mismatch")
    native = json.loads((folder / "native_readback.json").read_text("utf8"))
    (row,) = [r for r in native["sheets"] if r["code"] == code]
    (dxf,) = folder.glob(drawing_no(code) + "_*.dxf")
    require(row["source_sha256"] == sha(path) and row["readonly_reopen"], "source identity")
    for ext in (".dwg", ".pdf", ".dxf"):
        f = dxf.with_suffix(ext)
        require(row["sha256"][f.name] == sha(f), "changed " + ext)
    parsed, definitions = sc.with_blocks(dxf)
    scan = sc.inspect_sheet(dxf, native=native, parsed_blocks=(parsed, definitions))
    ents = parsed[1]
    report = mod.audit(path, source, row, ents, dxf)
    if data["family"] in ("standard", "helical"):
        from visible_edges import standard_check
        from section_review import section_gate
        strict = section_gate(dxf, parsed, caption=True, paper=mod.sheet(source)[0], template_shx=True)
        report["strict_audit"] = strict
        if not strict["ok"]:
            report.setdefault("gaps", []).append("strict_audit")
        if data["family"] == "helical":
            from form_solids import sleeve
            from visible_edges import check_body
            envelope = sleeve(source["length"], source["R"], source["r"])
            contours = check_body(envelope, source, dxf, parsed)
            contours["excluded"].append("physical_helical_edges_use_conventional_envelope")
            report["helix"] = source["helix"]
        else:
            contours = standard_check(path, source, dxf, parsed)
        report["visible_edges"] = contours
        if contours["failed"]:
            report.setdefault("gaps", []).extend(contours["failed"])
    return dict(
        status="PASS_SCOPED"
        if scan["status"] == "CLEAR_SCOPED" and not report.get("gaps")
        else "REVIEW",
        scan=scan,
        verification=report,
    )


if __name__ == "__main__":
    import sys

    job = Path(sys.argv[1]).resolve()
    spec = preflight(job)
    results = {
        code: review(job.parent / spec["run"], code, (job.parent / src["file"]).resolve())
        for code, src in spec["sources"].items()
    }
    print(json.dumps(results, indent=2, ensure_ascii=False))
    raise SystemExit(int(any(r["status"] == "REVIEW" for r in results.values())))
