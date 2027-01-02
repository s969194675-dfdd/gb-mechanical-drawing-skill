"""One-way checks of a completed local run. Never use stored commands or locations."""
from pathlib import Path
from tempfile import mkdtemp
from _common import require, sha, strict_json


def fingerprints(root):
    return {p.relative_to(root).as_posix():sha(p) for p in sorted(root.rglob("*"))
            if p.is_file() and p!=root/"manifest.json"}


def verify(root,path,src,plan):
    data=strict_json(root/"manifest.json")
    require(data["schema"]==1 and sha(path)==data["job"]==plan["job_sha256"]
            and sha(src)==data["step"]==plan["source_sha256"],"input identity")
    actual=fingerprints(root)
    require(data["files"]==actual,"run files changed")
    require({"plan.json","review.json","checks.json","environment.json","sheet.json",
             "execution.json","native/native_readback.json"}<=set(actual),"incomplete run")
    require(strict_json(root/"execution.json")["status"]=="COMPLETED","incomplete execution")
    from drawing_job import digest
    require(digest(strict_json(root/"plan.json"))==digest(plan),"plan differs from fresh analysis")
    return data


def replay(path,plan,root,save):
    from job_review import review
    from drawing_job import validate
    job,src=validate(path)
    require(root.is_dir() and not root.is_symlink(),"invalid run directory")
    root=root.resolve(strict=True)
    require(root.parent==path.resolve().parent and root.name.startswith("job-"),"unrelated run")
    before=verify(root,path,src,plan)
    out=Path(mkdtemp(prefix="review-",dir=root.parent))
    dxf=root/"native"/(job["drawing"]["number"]+".dxf")
    report=review(plan,src,dxf,out,save)
    require(before==verify(root,path,src,plan),"run changed during review")
    save(out/"review.json",report)
    save(out/"manifest.json",dict(input_manifest=sha(root/"manifest.json"),files=fingerprints(out)))
    return dict(status=report["status"],delivery=report["delivery"],directory=str(out),
                failures=report["failures"],quality=report["quality"],native_reopen="EXISTING_RECEIPT")
