"""Isolated classroom samples only. No existing documents may be open."""

from _common import read_json as _read_json, sha, drawing_no
import time
from pathlib import Path
from cad_session import session, render

from panel_drawing import scheme, emit
import re
import argparse


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("job", type=Path)
    args = ap.parse_args()
    job = _read_json(args.job)
    root = args.job.resolve().parent
    cases = _read_json(root / "parts.json")
    if sha(root / "parts.json") != job["source_sha256"]:
        raise ValueError("design changed")
    if not re.fullmatch("pass[0-2]", job["run"]):
        raise ValueError("unexpected output")
    batch = []
    for code, style in job["styles"].items():
        if not re.fullmatch("N[0-9]{2,3}", code) or not set(style) <= set(
            ["drag", "omit_fill", "angle_shift"]
        ):
            raise ValueError("invalid request")
        (data,) = [p for p in cases if p["code"] == code]
        scheme(data)
        batch.append((code, data, style))
    if not batch:
        raise ValueError("empty job")
    out = root / job["run"]
    with session(out) as (app, report):
        for code, data, style in batch:
            time.sleep(2)
            stem = out / (drawing_no(code) + "_视图决策练习_A4")
            render(
                app,
                report,
                code,
                "A4",
                stem,
                lambda draw: emit(draw, data, style),
                root / "parts.json",
                job["source_sha256"],
            )


if __name__ == "__main__":
    main()
