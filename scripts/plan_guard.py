"""Training adapter for a closed planning schema. Reads only authoritative inputs, never a scoring key."""

import math, json
from step_views import require, sha
from thread_evidence import validate
from standard_forms import analyze
from overview_fit import fit


def reconcile(plan, evidence):
    """Apply only verifiable values. A hold prevents any unsupported CAD emission."""
    a, b = [analyze(evidence / (name + ".step")) for name in ("TA", "TB")]
    c = json.loads((evidence / "constraints.json").read_text("utf8"))
    l, r, t, z = a["key"]
    major = a["thread"]["major"]
    start = a["measured"]["start"]
    model = {
        "A": [
            a["label"],
            major,
            a["thread"]["minor"],
            270,
            major,
            a["length"] - start,
            l - t,
            r - l + 2 * t,
            2 * t,
            a["R"] + z,
            start - a["groove"],
            2,
        ],
        "B": [
            b["label"],
            b["thread"]["minor"],
            b["thread"]["major"],
            270,
            b["thread"]["major"],
            8 * b["length"] * (b["R"] - b["r"]),
            2,
        ],
    }
    for name, card, m in zip("CD", c["ambiguous"], c["measurement"], strict=True):
        try:
            validate(card, m)
        except ValueError:
            model[name] = ["HOLD"]
        else:
            model[name] = ["DRAW"]
    for name, dims in zip("EF", c["boxes"], strict=True):
        proposal = fit(*dims)
        views = proposal["views"]
        (other,) = set(views) - {"F"}
        model[name] = [proposal["paper"], proposal["k"], other, *views["F"][:2], *views[other][:2]]
    tree = c["tree"]

    def qty(key, stack=()):
        require(key not in stack and len(stack) < 32, "BOM cycle")
        if key not in tree:
            require(key in "UVW" and len(key) == 1, "unsupported leaf")
            return [int(k == key) for k in "UVW"]
        total = [0, 0, 0]
        for part, n in tree[key].items():
            require(type(n) is int and n > 0, "invalid multiplicity")
            total = [t + n * d for t, d in zip(total, qty(part, stack + (key,)))]
        return total

    quantities = qty("root")
    model["G"] = [*quantities, sum(quantities)]
    model["H"] = [
        next(
            (
                i
                for i, grid in enumerate(c["rays"], 1)
                if len(grid) == 9
                and all(t is not None and (u is None or u - t >= 0.0001) for t, u in grid)
            ),
            0,
        )
    ]
    origin = dict(
        A="TA STEP + design",
        B="TB STEP + design",
        C="thread authority",
        D="thread extent",
        E="drawing bounds",
        F="drawing bounds",
        G="occurrence tree",
        H="first-hit rays",
    )
    require(type(plan) is dict and plan.keys() == model.keys(), "schema mismatch")
    edits = []
    for key, target in model.items():
        actual = plan[key]
        require(type(actual) is list and len(target) == len(actual), "wrong arity")
        for i, (x, y) in enumerate(zip(actual, target)):
            require(
                (type(y) is str and type(x) is str and 0 < len(x) <= 64)
                or (type(y) in (int, float) and type(x) in (int, float) and math.isfinite(x)),
                "wrong type",
            )
            if x != y:
                edits.append(dict(task=key, index=i, original=x, corrected=y, basis=origin[key]))
    return model, edits


def cad_job(validated, evidence, run="run4"):
    canonical, diff = reconcile(validated, evidence)
    require(not diff and canonical == validated, "unresolved plan")
    sources = {}
    for code, task, name in [("N34", "A", "TA"), ("N35", "B", "TB")]:
        path = evidence / (name + ".step")
        data = analyze(path)
        require(
            data["label"] == validated[task][0] and validated[task][-1] == 2,
            "invalid drawing request",
        )
        sources[code] = dict(
            family="standard",
            file="cases/blind/" + path.name,
            sha256=sha(path),
            evidence=sha(path.with_suffix(".json")),
        )
    return dict(run=run, sources=sources)
