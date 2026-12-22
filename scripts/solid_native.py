"""Isolated STEP practice sheets and native oblique-section laboratory."""

import argparse
import json
import re
import time
from pathlib import Path

import native_section_lab as exercise
from _common import drawing_no, read_json as _read_json, sha
from cad_session import render, review_batch, session
from solid_readback import review
from solid_sheets import emit, plan
from step_views import extract


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("job", type=Path)
    args = ap.parse_args()
    job = _read_json(args.job)
    root = args.job.resolve().parent
    if not re.fullmatch(r"run[0-9]{1,3}", job["run"]):
        raise ValueError("unexpected output")
    batch = []
    for code, row in job["sources"].items():
        if not re.fullmatch("N[0-9]{2,3}", code):
            raise ValueError("bad code")
        path = (root / row["file"]).resolve()
        h = sha(path)
        if h != row["sha256"]:
            raise ValueError("source changed")
        if row.get("mode") == "native_section_lab" or code == "N18":
            if path.suffix.lower() != ".dwg":
                raise ValueError("DWG required for native section lab")
            data = ("lab", row.get("solid_model"), row.get("frames"))
        else:
            if path.suffix.lower() not in (".step", ".stp"):
                raise ValueError("STEP only")
            if code == "N19" and job.get("negative_control") is not True:
                raise ValueError("N19 reserved for fault injection")
            data = extract(path)
            plan(data)
        batch.append((code, path, h, data))
    if not batch:
        raise ValueError("empty job")
    out = root / job["run"]
    with session(out) as (app, report):
        for code, path, digest, data in batch:
            is_lab = isinstance(data, tuple) and data[0] == "lab"
            if is_lab:
                _, solid_model, frames = data
                solid_path = (root / solid_model).resolve() if solid_model else None
                data = exercise.prepare(app, out, path, solid_model=solid_path, frames=frames)
            else:
                (out / (code + ".json")).write_text(
                    json.dumps(data, indent=2, ensure_ascii=False), "utf8"
                )
            time.sleep(2)
            paper = plan(data)["paper"] if not is_lab else "A4"
            stem = out / (drawing_no(code) + "_实体投影复核_" + paper)
            render(
                app,
                report,
                code,
                paper,
                stem,
                lambda draw, _d=data, _c=code, _lab=is_lab: (
                    exercise.oblique(draw, _d, code=_c)
                    if _lab
                    else emit(draw, _d, _c, negative=_c == "N19")
                ),
                path,
                digest,
            )
    return review_batch(out, batch, review)


if __name__ == "__main__":
    raise SystemExit(main())
