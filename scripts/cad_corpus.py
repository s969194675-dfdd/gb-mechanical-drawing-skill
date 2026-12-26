"""Replay a local, hash-pinned CAD export matrix. Never rewrite the expected verdicts."""
import argparse
from pathlib import Path
import sys

from _common import pinned, strict_json, require
from profile_setup import encode
from review_sheet import HINT, review
from drawing_profile import PRESETS


def replay(manifest):
    manifest = Path(manifest)
    root = manifest.resolve().parent
    raw = strict_json(manifest)
    require(isinstance(raw, dict) and set(raw) == {"schema", "cases"}
            and type(raw["schema"]) is int and raw["schema"] == 1
            and isinstance(raw["cases"], list) and raw["cases"], "invalid corpus")
    results = []
    seen = set()
    for case in raw["cases"]:
        name = case["id"]
        require(case.get("profile", "auto") in (*PRESETS, "auto"), "invalid profile")
        if "layout" in case:
            require(isinstance(case["layout"], str) and case["layout"].strip(), "invalid layout")
        require(isinstance(name, str) and name.strip() and name not in seen, "missing or duplicate case id")
        seen.add(name)
        require(not set(case) - {"id", "inputs", "profile", "layout", "expect"}, "unknown case keys")
        files = {}
        for key, item in case["inputs"].items():
            require(key in {"dxf", "pdf", "step", "mapping", "checks"}, "unknown evidence")
            require(set(item) == {"path", "sha256"} and not Path(item["path"]).anchor,
                    "relative evidence path and sha256 required")
            files[key] = pinned(root, item["path"], item["sha256"])
        dxf = files.pop("dxf")
        pdf = dxf.with_suffix(".pdf")
        require(files.pop("pdf", None) == (pdf.resolve() if pdf.exists() else None), "unbound PDF")
        result, _ = review(dxf, profile=case.get("profile", "auto"), layout=case.get("layout"), **files)
        expected = case["expect"]
        require(isinstance(expected, dict) and {"status", "checks", "rules"} <= set(expected)
                and not set(expected) - {"status", "profile_status", "checks", "rules"}
                and expected["status"] in ("CLEAR_SCOPED", "PARTIAL", "REVIEW")
                and isinstance(expected["checks"], dict) and not set(expected["checks"]) - HINT.keys()
                and all(v in ("CLEAR_SCOPED", "REVIEW", "PARTIAL", "UNVERIFIED")
                        for v in expected["checks"].values())
                and isinstance(expected["rules"], list)
                and all(isinstance(v, str) and v for v in expected["rules"]), "invalid expected results")
        actual = dict(status=result["status"], profile_status=result["profile_status"],
                      checks={k: v["status"] for k, v in result["checks"].items() if v["status"] != "NOT_TESTED"},
                      rules=sorted({row["rule"] for row in result["findings"]}))
        matched = (actual["status"] == expected["status"]
                   and actual["profile_status"] == expected.get("profile_status", actual["profile_status"])
                   and actual["checks"] == expected["checks"]
                   and set(expected["rules"]) == set(actual["rules"]))
        results.append(dict(id=name, matched=matched, actual=actual, expected=expected))
    return dict(matched=all(row["matched"] for row in results), cases=results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    try:
        report = replay(args.manifest)
        print(encode(report), end="")
        sys.exit(int(not report["matched"]))
    except Exception as exc:
        print(encode(dict(status="ERROR", error=str(exc))), file=sys.stderr)
        sys.exit(2)
