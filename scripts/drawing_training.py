"""Run and score the GB/T engineering drawing training bank. Answers stay separate."""
from _common import read_json as _read_json
import argparse
import copy
import json
import math
import re
from pathlib import Path

REFS = Path(__file__).resolve().parents[1] / "references" / "fixtures"
TASK_PATH = REFS / "drawing_training_tasks.json"
KEY_PATH = REFS / "drawing_training_key.json"
CASE_ID = re.compile(r"[TH]\d{2}")


def read(path):
    return _read_json(path)


def validate(task_doc, key_doc=None):
    if (not isinstance(task_doc, dict) or type(task_doc.get("schema")) is not int
            or task_doc["schema"] != 1 or not task_doc.get("batch")
            or not isinstance(task_doc.get("cases"), list) or not task_doc["cases"]):
        raise ValueError("invalid task document")
    ids = set()
    for case in task_doc["cases"]:
        cid = case["id"]
        if (not CASE_ID.fullmatch(cid) or cid in ids or case["split"] not in ("practice","holdout")
                or not isinstance(case.get("fields"), dict) or not case["fields"]
                or not case.get("prompt")):
            raise ValueError(f"invalid question: {cid}")
        ids.add(cid)
    if key_doc is None:
        return
    if (not isinstance(key_doc,dict) or type(key_doc.get("schema")) is not int or key_doc["schema"] != 1
            or key_doc.get("batch") != task_doc["batch"] or set(key_doc.get("key",{})) != ids):
        raise ValueError("answer-key version or coverage mismatch")
    for case in task_doc["cases"]:
        item=key_doc["key"][case["id"]]
        tolerance = item.get("numeric_tolerance", {})
        if (set(item["values"]) != set(case["fields"]) or set(tolerance) - set(case["fields"])
                or not item.get("note")
                or any(type(x) not in (int,float) or not math.isfinite(x) or x < 0 for x in tolerance.values())):
            raise ValueError(f"{case['id']}: key does not align with question")


def select(task_doc, split):
    validate(task_doc)
    return [case for case in task_doc["cases"] if split == "all" or case["split"] == split]


def check(answer, expected, tol):
    if type(expected) is bool:
        return type(answer) is bool and answer is expected
    if type(expected) in (int,float):
        return (type(answer) in (int,float) and math.isfinite(answer)
                and abs(answer-expected) <= tol)
    if isinstance(expected,list):
        return (isinstance(answer,list) and len(answer)==len(expected)
                and all(check(a,b,tol) for a,b in zip(answer,expected)))
    if isinstance(expected,str):
        return isinstance(answer,str) and answer.strip() == expected
    return expected == answer


def grade(task_doc, key_doc, answers, split="all", reveal=False):
    validate(task_doc,key_doc)
    cases=select(task_doc,split)
    if not isinstance(answers,dict):
        raise ValueError("answer file must map case IDs to answer field objects")
    unknown = set(answers) - {c["id"] for c in cases}
    if unknown:
        raise ValueError(f"unexpected case IDs: {', '.join(sorted(unknown))}")
    rows=[]
    for case in cases:
        ident=case["id"]
        key=key_doc["key"][ident]
        given=answers.get(ident,{})
        if not isinstance(given,dict):
            raise ValueError(f"{ident}: answer must be a field object")
        extra=set(given)-set(key["values"])
        if extra:
            raise ValueError(f"{ident}: unexpected field(s) {', '.join(sorted(extra))}")
        checks=[]
        for field,want in key["values"].items():
            yes=given.get(field)
            status="NOT_EVALUATED" if yes is None else (
                "PASS" if check(yes,want,key.get("numeric_tolerance",{}).get(field,1e-7)) else "FAIL")
            row={"field":field,"status":status}
            if reveal:
                row.update(expected=want,observed=yes)
            checks.append(row)
        status="FAIL" if any(x["status"]=="FAIL" for x in checks) else (
               "NOT_EVALUATED" if any(x["status"]=="NOT_EVALUATED" for x in checks) else "PASS")
        row={"id":ident,"topic":case["topic"],"status":status,"checks":checks}
        if reveal:
            row["explanation"]=key["note"]
        rows.append(row)
    return {"batch":task_doc["batch"],"split":split,"scope":"structured exercise answers only",
            "cases":len(rows),"cases_passed":sum(r["status"]=="PASS" for r in rows),
            "cases_failed":sum(r["status"]=="FAIL" for r in rows),
            "cases_not_evaluated":sum(r["status"]=="NOT_EVALUATED" for r in rows),
            "fields_passed":sum(x["status"]=="PASS" for r in rows for x in r["checks"]),
            "fields_total":sum(len(r["checks"]) for r in rows),"results":rows}


def mutation(value, tolerance=1e-7):
    if type(value) is bool:
        return not value
    if type(value) in (int,float):
        return value + max(1,2*tolerance)
    if isinstance(value,list) and not value:
        return [1]
    if isinstance(value,list) and value:
        return [mutation(value[0],tolerance),*value[1:]]
    if isinstance(value,str):
        return "WRONG_"+value
    raise ValueError("no defined mutation")


def selftest(tasks, key):
    validate(tasks,key)
    good={case:copy.deepcopy(x["values"]) for case,x in key["key"].items()}
    bad=copy.deepcopy(good)
    for ident,vals in bad.items():
        field=next(iter(vals))
        vals[field]=mutation(vals[field],key["key"][ident].get("numeric_tolerance",{}).get(field,1e-7))
    exercises=len(good)
    reports=[grade(tasks,key,g) for g in (good,bad,{})]
    if [reports[i][k] for i,k in enumerate(("cases_passed","cases_failed","cases_not_evaluated"))] != [exercises]*3:
        raise RuntimeError("scoring control failed")
    if check(True,1,1e-7) or check(1,True,1e-7) or check([29,19],[19,29],1e-7):
        raise RuntimeError("type or ordered-list check failed")
    return {"clean_controls_passed":exercises,"mutations_detected":exercises,
            "blank_answers_not_evaluated":exercises,"answer_key_used":True,
            "scope":"scorer self-test, not model or CAD performance"}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch",choices=("original","section"),default="original",
                        help="section = exposed axial section and layout practice set")
    sub=parser.add_subparsers(dest="command",required=True)
    for mode in ("questions","grade"):
        a=sub.add_parser(mode)
        a.add_argument("--split",choices=["practice","holdout","all"], default="practice")
        if mode=="grade":
            a.add_argument("answers",type=Path)
            a.add_argument("--reveal",action="store_true")
    sub.add_parser("selftest")
    sub.add_parser("specimens")
    args=parser.parse_args()
    section=args.batch=="section"
    if section and (args.command=="specimens" or getattr(args,"split",None)=="holdout"):
        parser.error("the section set has only exposed practice questions and no PDF fixtures")
    task_path,key_path=(REFS/"section_tasks.json",REFS/"section_key.json") if section else (TASK_PATH,KEY_PATH)
    try:
        if args.command=="specimens":
            from drawing_training_fixtures import build, fixture_report
            with build() as doc:
                result=fixture_report(doc)
            if not result["matches_expected"]:
                raise RuntimeError("synthetic PDF readback mismatch")
        else:
            tasks=read(task_path)
            if args.command=="questions":
                result={"batch":tasks["batch"],"cases":select(tasks,args.split)}
            elif args.command=="grade":
                result=grade(tasks,read(key_path),read(args.answers),args.split,args.reveal)
            else:
                result=selftest(tasks,read(key_path))
    except (OSError,ValueError,KeyError,TypeError,RuntimeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result,ensure_ascii=False,indent=2))
    if args.command=="grade":
        return int(bool(result["cases_failed"] or result["cases_not_evaluated"]))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
