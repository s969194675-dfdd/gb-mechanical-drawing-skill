"""One STEP, a fresh task directory, native authoring and a new evidence replay."""
import shutil
import stat
from pathlib import Path
from tempfile import mkdtemp

from _common import require, sha


def identify(source):
    """Determine the exterior topology before choosing a strict geometry adapter."""
    import ocp_core as oc
    from drawing_job import analyze
    from step_views import extract
    body = oc.shape(source)
    cylinders = oc.cylinders(body)
    sides = 0
    for face in oc.walk(body,oc.TopAbs_FACE):
        surface = oc.BRepAdaptor_Surface(oc.TopoDS.Face_s(face))
        if surface.GetType()==oc.GeomAbs_Plane:
            sides += abs(surface.Plane().Axis().Direction().Z())<1e-8
        else:
            require(surface.GetType()==oc.GeomAbs_Cylinder,"UNSUPPORTED_SURFACE")
    exterior = any(not c["inside"] for c in cylinders)
    if exterior and not sides:
        analyze(source)
        return "round"
    if not exterior and sides==4 and cylinders:
        model = extract(source,grouped=True)
        require(model["kind"]=="plate" and model["axis"]=="Z","OUTSIDE_PLATE")
        return "plate"
    raise ValueError("UNSUPPORTED_OR_AMBIGUOUS_EXTERIOR")


def draw(step,number,name,policy=None,font="gbt_shx",plan_only=False):
    import drawing_job as job
    from job_evidence import replay
    result = dict(status="BLOCKED",stage="input",delivery="UNVERIFIED",
                  visual_inspection="UNVERIFIED")
    try:
        require(step.suffix.lower() in (".stp",".step") and step.is_file()
                and not step.is_symlink() and not (getattr(step.lstat(),"st_file_attributes",0)
                & stat.FILE_ATTRIBUTE_REPARSE_POINT),"INVALID_STEP")
        original = sha(step)
        root = Path(mkdtemp(prefix="drawing-",dir=Path.cwd()))
        src = root/"part.step"
        path = root/"job.json"
        result.update(workspace=str(root),source_sha256=original)
        with step.open("rb") as inp, src.open("xb") as out:
            shutil.copyfileobj(inp,out)
        def unchanged():
            require(sha(step)==original==sha(src),"SOURCE_CHANGED")
        unchanged()
        result["stage"]="recognition"
        template = identify(src)
        result.update(template=template,stage="task")
        job.initialize(src,number,name,template,policy,font)
        result.update(task=str(path),stage="planning")
        plan = job.execute(path,"plan")
        unchanged()
        state = plan["planning"]
        if state!="READY" or plan_only:
            job.save(root/"preview.json",plan)
            return dict(result,status=state,reason=plan.get("reason"),preview=str(root/"preview.json"))
        result["stage"]="native"
        native = job.run(path,plan)
        if native.get("status")!="CLEAR_SCOPED":
            return dict(result,**native)
        directory = Path(native["directory"])
        result.update(stage="replay",directory=str(directory))
        unchanged()
        fresh = job.execute(path,"plan")
        require(fresh["planning"]=="READY" and fresh["semantic_sha256"]==plan["semantic_sha256"]
                and fresh["job_sha256"]==plan["job_sha256"],"REPLAN_CHANGED")
        audit = replay(path,fresh,directory,job.save)
        unchanged()
        result["review"] = audit
        if audit["status"]!="CLEAR_SCOPED" or audit["failures"]:
            return dict(result,status="REVIEW",delivery="REVIEW",reason="REPLAY_NOT_CLEAR")
        files = {ext:str(directory/"native"/(number+"."+ext)) for ext in ("dwg","dxf","pdf")}
        require(all(Path(f).is_file() for f in files.values()),"INCOMPLETE_OUTPUT")
        result.update(status="CLEAR_SCOPED",stage="complete",delivery="PARTIAL",files=files)
    except Exception as exc:
        result.update(status="BLOCKED",reason=str(exc))
    return result
