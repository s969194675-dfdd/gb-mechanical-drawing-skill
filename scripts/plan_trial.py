"""Reproduce frozen planning scores, corrections, negative controls and CAD job binding."""

from pathlib import Path
import json, copy
from step_views import require, sha
from plan_guard import reconcile, cad_job
from plan_score import score, parse


def evaluate(root):
    exam = root / "exam"
    evidence = root / "cases/blind"
    load = lambda name: parse((exam / name).read_text("utf8"))
    for path, digest in load("sealed.json")["sha256"].items():
        target = root / path
        if path == "scripts/plan_score.py":
            import ast

            def functions(file):
                module = ast.parse(file.read_text("utf8"))
                return [ast.dump(n) for n in module.body if isinstance(n, ast.FunctionDef)]

            require(
                functions(target) == functions(Path(__file__).with_name("plan_score.py")),
                "scorer functions changed",
            )
        require(sha(target) == digest, "changed benchmark " + path)
    key = load("key.json")
    protocol = load("protocol.json")
    result = {"models": {}, "controls": []}
    job = None
    for agent in load("responses.json"):
        model = agent["model"]
        require(
            model not in result["models"] and agent["prompt_sha256"] == sha(exam / "prompt.txt"),
            "response identity",
        )
        item = dict(status="HOLD")
        result["models"][model] = item
        try:
            answer = parse(agent["raw"])
            item["before"] = score(answer, key)
            plan, edits = reconcile(answer, evidence)
            item.update(status="VALIDATED", after=score(plan, key), edits=edits, final=plan)
            if item["after"]["tasks"] != protocol["tasks"]:
                item["status"] = "HOLD"
                continue
            selected = cad_job(plan, evidence)
            require(job in (None, selected), "divergent CAD jobs")
            job = selected
        except (ValueError, TypeError, OverflowError) as exc:
            item.update(status="HOLD", error=str(exc))
            item.setdefault("before", dict(tasks=0, fields=0))
    require(len(result["models"]) == 2, "two models required")
    for keyname, i, val in [
        ("A", 7, 16),
        ("B", 4, 16),
        ("C", 0, "DRAW"),
        ("E", 1, 1),
        ("G", 0, 8),
        ("H", 0, 1),
    ]:
        altered = copy.deepcopy(key)
        altered[keyname][i] = val
        before = score(altered, key)
        require(before["tasks"] == 7, "control missed")
        try:
            cad_job(altered, evidence)
        except ValueError:
            pass
        else:
            raise ValueError("uncorrected plan released")
        fixed, edits = reconcile(altered, evidence)
        require(
            len(edits) == 1 and fixed == key and not reconcile(fixed, evidence)[1], "repair failed"
        )
        result["controls"].append(dict(before=before, edit=edits[0], after=score(fixed, key)))
    for bad in [{}, dict(key, Z=[]), dict(key, H=[True]), dict(key, B=[1, 2, 3])]:
        try:
            reconcile(bad, evidence)
        except ValueError:
            continue
        raise ValueError("bad schema accepted")
    result["rejected_schemas"] = 4
    return result, job


if __name__ == "__main__":
    import sys

    root = Path(sys.argv[1]).resolve()
    result, job = evaluate(root)
    require(result == json.loads((root / "exam/scores.json").read_text("utf8")), "score drift")
    require(job and job == json.loads((root / "job4.json").read_text("utf8")), "CAD job drift")
    print(json.dumps(result, ensure_ascii=False))
