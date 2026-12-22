"""Recheck feature classification against a pinned STEP inventory."""

from _common import sha
import feature_inventory as entry
from product_tree import scan
from instance_bom import bom
from pathlib import Path
from collections import Counter
import json, sys


def test(root, proof):
    root = Path(root)
    proof = Path(proof)
    byname = {q.name: q for q in root.rglob("*") if q.suffix.lower() in [".step", ".stp"]}

    def load(name):
        return json.loads((proof / (name + ".json")).read_text("utf8"))

    def source(row):
        p = byname[row.get("file", row.get("filename"))]
        if sha(p) != row["sha256"]:
            raise ValueError(p)
        return p

    axes = {r["filename"]: r["result"] for r in load("axis")}
    bores = load("bores")
    refs = load("instances")
    if len(byname) != len(bores) + len(refs):
        raise ValueError("input count")
    if len(set(r["file"] for r in bores + refs)) != len(byname):
        raise ValueError("input keys")
    for r in bores:
        item = entry.analyze(source(r))
        if (
            item["axis"] != axes.get(r["file"])
            or r["bores"] != item["bores"]
            or r["review"] != item["review"]
        ):
            raise ValueError("classification changed " + r["file"])
    for r in refs:
        occ, shapes, body = scan(source(r))
        if occ != r["leaves"] or bom(occ) != r["table"]:
            raise ValueError("assembly changed " + r["file"])
    print(
        json.dumps(
            dict(
                singles=len(bores),
                assemblies=len(refs),
                types=Counter(r["kind"] for r in axes.values()),
                holes=Counter(b["kind"] for r in bores for b in r["bores"]),
                manual=sum(len(r["review"]) for r in bores),
                leaves=sum(len(r["leaves"]) for r in refs),
                table_rows=sum(len(r["table"]) for r in refs),
            )
        )
    )


if __name__ == "__main__":
    test(sys.argv[1], sys.argv[2])
