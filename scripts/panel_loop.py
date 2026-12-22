"""Rebuild isolated training drawings after detecting a limited presentation error."""

from _common import drawing_no
import argparse
import json
from pathlib import Path
import subprocess
import sys
from panel_review import sha, read, inspect
from projection_choice import choose

COSMETIC = {
    "DIAMETER_LAYOUT",
    "DXF_SPAN",
    "PDF_SPAN",
    "PDF_ARROWS",
    "DXF_ARROWS",
    "FILL",
    "CUT_ENDS",
    "ROW_AXIS",
}


def propose(issues, style):
    """Only select different rendering policies. Never touch model dimensions."""
    if not issues or set(issues) - COSMETIC:
        return None
    trial = dict(style)
    if set(issues) & {"DIAMETER_LAYOUT", "DXF_SPAN", "PDF_SPAN", "PDF_ARROWS", "DXF_ARROWS"}:
        if trial.get("drag"):
            trial.pop("drag")
        elif not trial.get("angle_shift"):
            trial["angle_shift"] = 10
        else:
            return None
    if "FILL" in issues:
        trial.pop("omit_fill", None)
    # New renderer joins common horizontal axes and draws parallel section ends.
    return trial


def save(p, record):
    with p.open("x", encoding="utf8") as f:
        json.dump(record, f, ensure_ascii=False, indent=2, allow_nan=False)


def build(root, job):
    if (root / read(job)["run"]).exists():
        raise FileExistsError("never replace a pass")
    subprocess.run(
        [sys.executable, "-B", str(Path(__file__).with_name("panel_native.py")), str(job)],
        check=True,
        timeout=600,
    )


def run(root, *, demo=False, resume=False, dry=False, limit=2):
    root = root.resolve()
    if limit not in (0, 1, 2):
        raise ValueError("at most two repairs")
    if (root / "outcome.json").exists():
        raise FileExistsError("choose a new training folder")
    source = root / "parts.json"
    truth = root / "checks.json"
    digest = sha(source)
    frozen = sha(truth)
    cases = read(source)
    keys = read(truth)
    plans = {p["code"]: choose(p) for p in cases}
    styles = {code: {} for code in plans}
    if (
        not cases
        or len(plans) != len(cases)
        or len(keys) != len(plans)
        or set(plans) != {k["code"] for k in keys}
        or any(p["status"] != "OK" for p in plans.values())
    ):
        raise ValueError("inconsistent batch or no plan")
    if demo:
        if set(styles) != {"N13", "N14", "N15"}:
            raise ValueError("demo fixtures only")
        styles["N13"] = {"drag": True}
        styles["N15"] = {"omit_fill": True}
    result = dict(source_sha256=digest, key_sha256=frozen, plans=plans, history=[], latest={})
    seen = set()
    unchanged = {}
    for n in range(limit + 1):
        job = root / ("job" + str(n) + ".json")
        folder = root / ("pass" + str(n))
        if sha(source) != digest or sha(truth) != frozen:
            raise ValueError("source changed")
        if n == 0 and resume:
            existing = read(job)
            if (
                existing["source_sha256"] != digest
                or existing["run"] != "pass0"
                or set(existing["styles"]) != set(plans)
            ):
                raise ValueError("inconsistent initial job")
            styles = existing["styles"]
        elif dry:
            break
        else:
            save(job, dict(source_sha256=digest, styles=styles, run=folder.name))
            build(root, job)
        if sha(source) != digest or sha(truth) != frozen:
            raise ValueError("source changed")
        receipt = read(folder / "native_readback.json")
        if receipt["PDFSHX"][0] != receipt["PDFSHX"][1]:
            raise ValueError("plot state")
        pending = {}
        for code, style in styles.items():
            (path,) = folder.glob(drawing_no(code) + "_*.dxf")
            (key,) = [k for k in keys if k["code"] == code]
            r = inspect(path, key, receipt, digest)
            if r["plan"]["style"] != style or r["plan"]["chosen"] != plans[code]["chosen"]:
                raise ValueError("stale layout")
            r.update(run=folder.name, dxf=path.relative_to(root).as_posix())
            result["history"].append(r)
            result["latest"][code] = r["dxf"]
            for name, h in r["sha256"].items():
                if Path(name).name != name:
                    raise ValueError("unexpected file")
                unchanged[folder / name] = h
            token = (code, tuple(r["issues"]), json.dumps(style, sort_keys=True))
            next_style = propose(r["issues"], style)
            if token not in seen and next_style is not None and n < limit:
                pending[code] = next_style
            seen.add(token)
            print(folder.name, code, r["status"], r["issues"], flush=True, file=sys.stderr)
        if not pending:
            break
        styles = pending
    if any(sha(path) != digest0 for path, digest0 in unchanged.items()):
        raise ValueError("prior drawing changed")
    final = {r["code"]: r["status"] for r in result["history"]}
    result["status"] = (
        "PASS_SCOPED"
        if len(final) == len(cases) and all(v == "PASS_SCOPED" for v in final.values())
        else "REVIEW"
    )
    if not dry:
        save(root / "outcome.json", result)
    return result


def replay(root):
    """Read-only comparison of every prior pass, its evidence and latest decisions."""
    record = read(root / "outcome.json")
    source = sha(root / "parts.json")
    if source != record["source_sha256"] or sha(root / "checks.json") != record["key_sha256"]:
        raise ValueError("stale inputs")
    latest = {}
    status = {}
    for row in record["history"]:
        if row["run"] not in ("pass0", "pass1", "pass2"):
            raise ValueError("unknown run")
        file = (root / row["dxf"]).resolve()
        if file.parent != (root / row["run"]).resolve():
            raise ValueError("unexpected evidence folder")
        (key,) = [k for k in read(root / "checks.json") if k["code"] == row["code"]]
        actual = inspect(file, key, read(file.parent / "native_readback.json"), source)
        if any(row[k] != v for k, v in json.loads(json.dumps(actual)).items()):
            raise ValueError("review changed " + row["code"])
        latest[row["code"]] = row["dxf"]
        status[row["code"]] = actual["status"]
    if latest != record["latest"] or set(latest) != {k["code"] for k in read(root / "checks.json")}:
        raise ValueError("incomplete results")
    return (
        "PASS_SCOPED" if status and all(v == "PASS_SCOPED" for v in status.values()) else "REVIEW"
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("batch", type=Path)
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--limit", type=int, default=2)
    ap.add_argument("--verify", action="store_true", help="read-only replay, never launch CAD")
    a = ap.parse_args()
    if a.verify:
        verdict = replay(a.batch)
        print(verdict)
        raise SystemExit(int(verdict != "PASS_SCOPED"))
    if a.dry and not a.resume:
        ap.error("--dry requires --resume to read an existing pass0")
    r = run(a.batch, demo=a.demo, resume=a.resume, dry=a.dry, limit=a.limit)
    print(r["status"])
    raise SystemExit(int(r["status"] != "PASS_SCOPED"))
