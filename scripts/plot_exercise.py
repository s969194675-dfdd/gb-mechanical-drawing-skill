"""Isolated classroom samples only. No existing documents may be open."""

from _common import sha, drawing_no
import time
from pathlib import Path
from cad_session import session, render

from blank_sheet import load_answer, emit, task_info, prepare
from sheet_layout import plan
import argparse


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("batch", type=Path)
    ap.add_argument("codes", nargs="+")
    args = ap.parse_args()
    root = args.batch.resolve()
    if len(set(args.codes)) != len(args.codes):
        raise ValueError("duplicate code")
    digests = {}
    for name in args.codes:
        digests[name] = sha(root / "answers" / (name + ".txt"))
        task_info(root / "public", name)
        dry = plan(**prepare(load_answer(root / "answers" / (name + ".txt"))))
        if dry["status"] != "OK":
            raise ValueError(name + " " + dry["status"])
    out = root / "native"
    with session(out) as (app, report):
        for code in args.codes:
            time.sleep(2)
            reply = root / "answers" / (code + ".txt")
            data = load_answer(reply)
            stem = out / (drawing_no(code) + "_孔板投影练习_A4")
            render(
                app,
                report,
                code,
                "A4",
                stem,
                lambda draw: emit(draw, data, code, root / "public"),
                reply,
                digests[code],
                answer=True,
            )


if __name__ == "__main__":
    main()
