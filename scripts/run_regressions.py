"""Run standalone regression scripts (100% self-contained by default)."""

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
OCP = {"step", "feature", "production", "advanced", "folded", "passages", "job_step"}
ALIASES = {"step-feature": "feature", "part-features": "features"}
GROUPS = [
    "scan",
    "release_gate",
    "features",
    "projection",
    "sections",
    "solids",
    "sheet",
    "exercise",
    "views",
    "step",
    "feature",
    "blocks",
    "session",
    "production",
    "advanced",
    "folded",
    "profile",
    "m2",
    "reliability",
    "review",
    "integrity",
    "rules",
    "plate",
    "complete",
    "catalog",
    "round_layout",
    "fonts",
    "exchange",
    "association",
    "delivery",
    "oblique",
    "job",
    "job_step",
    "passages",
]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--all", action="store_true")
    mode.add_argument("--no-ocp", action="store_true")
    mode.add_argument("--only", choices=[*GROUPS, *ALIASES])
    ap.add_argument("--drawings", type=Path, help="Optional external sheet directory for release_gate")
    ap.add_argument("--manifest", type=Path, help="Optional external release manifest JSON for release_gate")
    args = ap.parse_args()
    if not (HERE / "regression_scan.py").is_file():
        ap.error("Regression tests are unavailable in a minimal installation. Use the full installation.")
    groups = (
        [ALIASES.get(args.only, args.only)]
        if args.only
        else [k for k in GROUPS if not args.no_ocp or k not in OCP]
    )
    extra = {}
    if args.drawings or args.manifest:
        if not (args.drawings and args.manifest and args.drawings.is_dir() and args.manifest.is_file()):
            ap.error("Provide both --drawings (dir) and --manifest (file) together")
        extra["release_gate"] = [str(args.drawings), str(args.manifest)]
    total = passed = 0
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    for name in groups:
        cmd = [sys.executable, "-B", str(HERE / f"regression_{name}.py"), *extra.get(name, [])]
        try:
            p = subprocess.run(
                cmd, env=env, capture_output=True, encoding="utf8", errors="replace", timeout=300
            )
        except subprocess.TimeoutExpired:
            print("TIMEOUT", name)
            continue
        msg = p.stderr + "\n" + p.stdout
        counts = re.findall(r"(?m)^Ran (\d+) tests? in ", msg)
        n = int(counts[0]) if len(counts) == 1 else 0
        ok = bool(
            n
            and p.returncode == 0
            and re.search(r"(?m)^OK$", msg)
            and not re.search(r"(?m)^(FAILED|OK \()", msg)
        )
        print("PASS" if ok else "FAIL", name, n, flush=True)
        if not ok:
            print(msg, file=sys.stderr)
        passed += ok
        total += n
    print(f"{passed}/{len(groups)} groups, {total} tests")
    return int(passed != len(groups))


if __name__ == "__main__":
    raise SystemExit(main())
