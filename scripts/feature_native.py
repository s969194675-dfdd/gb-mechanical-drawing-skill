"""New practice output only. Refuse an existing CAD session or existing run directory."""

from _common import read_json as _read_json, sha, drawing_no
from feature_review import module, review
import time, json
from pathlib import Path
from cad_session import session, render, review_batch


import re
import argparse


def main(module=module, review=review):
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
        if path.suffix.lower() not in (".step", ".stp"):
            raise ValueError("STEP only")
        mod = module(row["family"])
        data = mod.analyze(path)
        data["family"] = row["family"]
        mod.sheet(data)
        batch.append((code, path, h, data))
    if not batch:
        raise ValueError("empty job")
    out = root / job["run"]
    with session(out) as (app, report):
        for code, path, digest, data in batch:
            mod = module(data["family"])
            (out / (code + ".json")).write_text(
                json.dumps(data, indent=2, ensure_ascii=False), "utf8"
            )
            time.sleep(2)
            paper = mod.sheet(data)[0]
            stem = out / (drawing_no(code) + "_几何复核_" + paper)
            render(
                app,
                report,
                code,
                paper,
                stem,
                lambda draw: mod.emit(draw, data, code),
                path,
                digest,
            )
    return review_batch(out, batch, review)


if __name__ == "__main__":
    raise SystemExit(main())
