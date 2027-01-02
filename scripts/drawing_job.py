"""Plan or author a flat disk or a rectangular through-plate on A3."""
import argparse
import hashlib
import json
import re
import math
import stat
from pathlib import Path, PureWindowsPath
from _common import require, sha, strict_json

PROTOCOL = "flat-round-1"
CHECKS = ("step_sections", "visible_edges", "through_holes", "axes", "round_dimensions",
          "strict", "lettering", "native_readback", "print", "layout", "visual_inspection")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False,
                           separators=(",", ":")).encode()).hexdigest()


def keys(data, required, optional=()):
    require(type(data) is dict and set(required) <= set(data) <= set(required) | set(optional),
            "INVALID_OR_MISSING_FIELD")


def validate(path):
    require(path.stat().st_size <= 16384, "JOB_SIZE")
    return validate_data(path.resolve(strict=True).parent, strict_json(path))


DIRECTIONS = {"fixed":0, "x_up":90, "x_down":-90, "y_down":180}


def initialize(step, number, name, template="round", policy=None, font="gbt_shx"):
    """Create one validated job next to a STEP, without overwriting earlier work."""
    path = step.with_name("job.json")
    task = dict(schema_version=1, task="author", job_id=number,
                drawing=dict(number=number,name=name), source=dict(step=step.name),
                template=template, lettering=dict(profile=font))
    if policy is not None:
        task["view_policy"] = policy
    validate_data(step.parent.resolve(strict=True),task)
    with path.open("x",encoding="utf8") as dest:
        json.dump(task,dest,ensure_ascii=False,indent=2)
    return dict(validation="VALID",file=str(path.resolve()))


def validate_data(root,job):
    keys(job, ("schema_version","job_id","task","source","drawing"), ("lettering","delivery","template","view_policy"))
    require(job.get("template","round") in ("round","plate"),"UNSUPPORTED_TEMPLATE")
    if "view_policy" in job:
        policy = job["view_policy"]
        require(isinstance(policy,str) and (policy=="fixed" or
                (job.get("template","round")=="round" and policy in ("auto",*DIRECTIONS))),
                "UNSUPPORTED_VIEW_POLICY")
    require(type(job["schema_version"]) is int and job["schema_version"] == 1, "SCHEMA")
    require(job["task"] == "author", "TASK")
    require(isinstance(job["job_id"],str) and re.fullmatch(r"[A-Z][A-Z0-9_-]{0,39}",job["job_id"]), "ID")
    keys(job["source"], ("step",))
    rel = job["source"]["step"]
    require(isinstance(rel,str) and len(rel)<=200 and rel.lower().endswith((".step",".stp")), "STEP")
    src = root
    for name in rel.split("/"):
        require(re.fullmatch(r"[\w-][\w.-]*",name) and not name.endswith(".") and
                not PureWindowsPath(name).is_reserved(), "UNSAFE_PATH")
        src = src/name
        require(not src.is_symlink() and not (getattr(src.lstat(),"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT), "REDIRECTED_PATH")
    require(src.resolve(strict=True).is_relative_to(root) and src.is_file(), "MISSING_STEP")
    d = job["drawing"]
    keys(d, ("number","name"), ("paper","orientation","projection","scale"))
    require(isinstance(d["number"], str) and re.fullmatch(r"[A-Z][A-Z0-9]{0,15}-[A-Z0-9]{1,16}",d["number"])
            and re.search(r"\d",d["number"]) and not re.search(r"-A\d+$",d["number"]), "NUMBER")
    require(isinstance(d["name"], str) and re.fullmatch(r"[\w()（） -]{1,20}",d["name"])
            and d["name"].strip(), "NAME")
    for k,v in dict(paper="A3",orientation="landscape",projection="first_angle",scale="1:1").items():
        require(d.setdefault(k,v)==v, "UNSUPPORTED_"+k.upper())
    font = job.setdefault("lettering",dict(profile="gbt_shx"))
    keys(font, ("profile",))
    require(font["profile"] in ("gbt_shx","ttf_fangsong"), "UNSUPPORTED_FONT")
    delivery = job.setdefault("delivery",dict(target="autocad",formats=["dwg","dxf","pdf"]))
    keys(delivery, ("target","formats"))
    formats = delivery["formats"]
    require(delivery["target"]=="autocad" and type(formats) is list and
            all(type(f) is str for f in formats) and sorted(formats)==["dwg","dxf","pdf"],"DELIVERY")
    return job,src


def analyze(src,turn=0.):
    from ocp_core import shape
    from feature_catalog import catalog
    from round_intent import plan
    sig = sha(src)
    body = shape(src)
    if turn:
        from job_orientation import rotate
        body = rotate(body,turn)
    inventory = catalog(body,sig)
    model = plan(body,inventory)
    require(model["flat_audit_supported"] and model["status"]=="MEASURED", "OUTSIDE_FLAT_ROUND")
    require(sha(src)==sig,"SOURCE_CHANGED")
    return model,inventory


def upper_pair(thickness,radius):
    from round_layout import FRAME, GAP
    # Include the frame and axis half-widths, plus printer quantization
    # reserve. Both views keep 3 mm centreline extensions on both sides.
    # The upper centring mark protrudes 5 mm into the sheet. Its tip
    # must also clear the thick outline, including the two half-widths.
    bottom = round(FRAME[3]-5-GAP-.75-thickness,6)
    return bottom,round(bottom-radius-6-GAP-.4,6)


def poses(model):
    """Deterministic paper-mm candidate set. Position the shape, not the STEP origin."""
    cx,cy = model["center_mm"]
    z = model["profile"][0]["low_mm"]
    radius = model["outer_mm"]/2
    t = model["thickness_mm"]
    # Pack both views up against the top frame only after normal alternatives fail.
    # Keep the full 3 mm extensions on each side, including the space between views.
    top_edge,near = upper_pair(t,radius)
    for x,y,bottom in dict.fromkeys([(160,122,228),
            (160,122,122+radius+22),(167,36+radius,36+2*radius+19),
            (170,29+radius,29+2*radius+14),(207,70+radius,70+2*radius+16),
            (160,275-t-24-radius,275-t),(160,near,top_edge)]):
        if bottom <= y+radius+6:
            continue
        yield [dict(view="top",offset=[x-cx,y-cy],scale=1),
               dict(view="front",offset=[x-cx,bottom-z],scale=1)]


def joint_poses(model):
    """Use residual headroom and sample the left corridor clear of the title."""
    from round_layout import FRAME, GAP
    cx,cy = model["center_mm"]
    radius = model["outer_mm"]/2
    z = model["profile"][0]["low_mm"]
    bottom,y = upper_pair(model["thickness_mm"],radius)
    xmin = math.ceil(FRAME[0]+GAP+radius+3)
    for x in dict.fromkeys([xmin+5,(160+xmin)//2,160,172]):
        yield [dict(view="top",offset=[x-cx,y-cy],scale=1),
               dict(view="front",offset=[x-cx,bottom-z],scale=1)]


def disk_cross(canvas, center, radius, holes):
    """Preserve complete local crosses, splitting the disk lines around them."""
    for fixed in (0,1):
        free=1-fixed
        low,high=center[free]-radius-3,center[free]+radius+3
        gaps=sorted((p[free]-r-3,p[free]+r+3) for p,r in holes
                    if abs(p[fixed]-center[fixed])<1e-5)
        for end,next_start in gaps+[(high,high)]:
            length=end-low
            # Metric CENTER2 repeats 19.05 + 3 * 3.175 mm. Use an even
            # number of periods and symmetric endpoints around the middle.
            periods=max(2,2*math.ceil((length/.4-5)/(2*28.575)))
            factor=length/(periods*28.575+5)
            require(.09<=factor<=.4,"CENTER2 segment outside supported range")
            a,b=list(center),list(center)
            a[free],b[free]=low,end
            canvas.line(tuple(a),tuple(b),"04_细点画线_中心",ltscale=factor)
            low=next_start


def record(job,model,inv,views):
    from drafting_canvas import RecordingCanvas
    c = RecordingCanvas("A3",False)
    title = job["drawing"]
    c.draw_frame_and_titleblock(title["name"],title["number"],"","1:1")
    border_count = len(c.operations)
    x,y = (a+b for a,b in zip(model["center_mm"],views[0]["offset"]))
    lo = views[1]["offset"][1]+model["profile"][0]["low_mm"]
    hi = lo+model["thickness_mm"]
    r = model["outer_mm"]/2
    c.circle((x,y),r)
    holes = [([a+b for a,b in zip(row["offset_mm"],views[0]["offset"])],
              row["stages"][0]["diameter_mm"]/2) for row in inv["bores"] if row!=model["center_bore"]]
    disk_cross(c,(x,y),r,holes)
    c.rect(x-r,lo,x+r,hi)
    axes = {x:[model["id"]]}
    walls = {}
    for ring in model["patterns"]:
        c.circle((x,y),ring["pitch_diameter_mm"]/2,"04_细点画线_中心",ltscale=.4)
    # Geometry order must not depend on source-bound feature hashes.
    for row in sorted(inv["bores"], key=lambda b: tuple(b["offset_mm"])):
        u,v = (a+b for a,b in zip(row["offset_mm"],views[0]["offset"]))
        h = row["stages"][0]["diameter_mm"]/2
        c.circle((u,v),h)
        if row != model["center_bore"]:
            c.circle_centerlines((u,v),h)
        axes.setdefault(u,[]).append(row["id"])
        for w in (u-h,u+h):
            walls.setdefault(w,[]).append(row["id"])
    for u in sorted(axes):
        c.line((u,lo-3),(u,hi+3),"04_细点画线_中心",ltscale=round(max(.09,min(.4,(hi-lo+6)/62)),3))
    for u in sorted(walls):
        c.hidden_line((u,lo),(u,hi))
    return dict(border=c.operations[:border_count],views=c.operations[border_count:],
                columns=sorted(axes.items()),walls=sorted(walls.items()))


def clear_marks(recording):
    from shapely.geometry import LineString,box
    from round_layout import GAP
    marks = [LineString(points) for points in (
        [(20,148.5),(30,148.5)],[(410,148.5),(420,148.5)],
        [(210,0),(210,10)],[(210,287),(210,297)])]
    for kind,a,b,layer,*_ in recording["views"]:
        if kind=="line":
            geom = LineString([a,b])
        elif kind=="circle":
            geom = box(a[0]-b,a[1]-b,a[0]+b,a[1]+b)
        else:
            geom = LineString([*a,a[0]])
        reserve = GAP+.25+(.25 if layer.startswith("01") else .125)+.05
        if any(geom.distance(mark)<reserve for mark in marks):
            return False
    return True


def compile_plan(job,src):
    import round_layout as rl
    from section_probe import probe
    if job.get("template")=="plate":
        from job_plate import compile_plate
        return compile_plate(job,src,["plate_complete" if k=="round_dimensions" else k for k in CHECKS])
    model,inv = analyze(src)
    attempts = []
    result = dict(protocol=PROTOCOL,job=job,source_sha256=model["source_sha256"],
                  template="flat_round",attempts=attempts,native="UNVERIFIED",delivery="UNVERIFIED",
                  required_checks={key:"UNVERIFIED" for key in CHECKS})
    # Vertical lower bound includes both envelopes, mandatory separation and frame gaps.
    minimum = model["outer_mm"]+model["thickness_mm"]+6+6+2*rl.GAP
    if minimum > rl.FRAME[3]-rl.FRAME[1]:
        result.update(planning="NO_LAYOUT",reason="A3_HEIGHT_BOUND",
                      minimum_mm=minimum,available_mm=rl.FRAME[3]-rl.FRAME[1])
        return result
    from job_orientation import interference, rotations
    policy = job.get("view_policy","auto")
    def candidates():
        if policy in ("auto","fixed") and not interference(model,inv):
            yield 0,model,inv
        if policy=="fixed":
            return
        choices = rotations(model,inv) if policy=="auto" else (DIRECTIONS[policy],)
        for turn in choices:
            rotated,inventory = analyze(src,turn)
            require(rotated["source_sha256"]==result["source_sha256"],"SOURCE_CHANGED")
            if not interference(rotated,inventory):
                yield turn,rotated,inventory

    for turn,current,inventory in candidates():
        for joint, options in ((False,poses(current)),(True,joint_poses(current))):
            for views in options:
                trial = rl._from_snapshot(current,inventory,views,(),20000,joint=joint)
                attempt = dict(views=views,status=trial["status"],nodes=trial["explored"],
                               candidates=trial["candidates"])
                if turn:
                    attempt["rotation_z"] = turn
                attempts.append(attempt)
                if trial["status"]!="OK":
                    continue
                drawing = record(job,current,inventory,views)
                if not clear_marks(drawing):
                    attempt.update(status="NO_LAYOUT",reason="CENTRING_MARK")
                    continue
                if turn:
                    result["rotation_z"] = turn
                result.update(views=views,layout=trial,recording=drawing)
                from job_orientation import verify_policy
                verify_policy(result)
                evidence = probe(src,result)
                result["section_probe"] = evidence
                result["planning"] = "REVIEW" if evidence["issues"] else "READY"
                return result
    result["planning"] = ("LIMIT" if any(a["status"]=="LIMIT" for a in attempts) else "NO_LAYOUT")
    result["reason"] = "BOUNDED_SEARCH_ONLY" if attempts else "PROJECTED_AXIS_CONFLICT"
    require(sha(src)==result["source_sha256"],"SOURCE_CHANGED")
    return result


def execute(path,command):
    require(path.stat().st_size<=16384, "JOB_SIZE")
    before = sha(path)
    job,src = validate(path)
    result = compile_plan(job,src) if command=="plan" else dict(validation="VALID",job=job)
    require(sha(path)==before,"JOB_CHANGED")
    return dict(result,semantic_sha256=digest(result),job_sha256=before)



def save(path,value):
    with path.open("x",encoding="utf8") as f:
        json.dump(value,f,allow_nan=False,ensure_ascii=False,indent=2)


def run(path,plan):
    from delivery_policy import plan as policy
    from job_native import author
    from job_review import review
    from tempfile import mkdtemp
    from contextlib import redirect_stdout
    import sys
    require(plan["planning"]=="READY","plan unavailable")
    job,src=validate(path)
    require(job==plan["job"] and sha(path)==plan["job_sha256"] and sha(src)==plan["source_sha256"],
            "source changed after planning")
    from job_orientation import verify_policy
    verify_policy(plan)
    font=job["lettering"]["profile"]
    d=job["drawing"]
    env=policy(task="author",target="autocad",template=job.get("template","round"),font=font,text=d["name"]+d["number"])
    if env["preflight"]!="READY":
        return dict(status="BLOCKED",stage="environment",preflight=env["preflight"],
                    blockers=env["blockers"],gaps=env["gaps"],delivery="UNVERIFIED")
    from job_evidence import fingerprints
    root=Path(mkdtemp(prefix="job-",dir=path.resolve().parent))
    record=dict(status="STARTED",job_sha256=plan["job_sha256"],semantic_sha256=plan["semantic_sha256"])
    try:
        save(root/"plan.json",plan)
        save(root/"environment.json",env)
        with redirect_stdout(sys.stderr):
            dxf=author(plan,src,root/"native",env["font"]["options"]["font_profile"])
        record.update(status="COMPLETED",native=dxf.relative_to(root).as_posix())
        save(root/"execution.json",record)
        result=review(plan,src,dxf,root,save)
        save(root/"review.json",result)
        require(sha(path)==plan["job_sha256"] and sha(src)==plan["source_sha256"],"input changed")
        save(root/"manifest.json",dict(schema=1,job=sha(path),step=sha(src),
            files=fingerprints(root)))
        return dict(status=result["status"],directory=str(root),delivery=result["delivery"],
                    failures=result["failures"],visual_inspection="UNVERIFIED")
    except Exception as exc:
        import traceback
        save(root/"failure.json",dict(stage=record["status"],error=str(exc),
            trace=traceback.format_exc()))
        return dict(status="BLOCKED",reason=str(exc),directory=str(root),delivery="UNVERIFIED")


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    commands=cli.add_subparsers(dest="command",required=True)
    for name in ("validate","plan","run","review"):
        sub=commands.add_parser(name)
        sub.add_argument("file",type=Path)
        if name=="review":
            sub.add_argument("--run-dir",required=True,type=Path)
    init=commands.add_parser("init")
    init.add_argument("step",type=Path)
    init.add_argument("--number",required=True)
    init.add_argument("--name",required=True)
    init.add_argument("--template",choices=["round","plate"],default="round")
    init.add_argument("--view-policy",choices=["auto",*DIRECTIONS])
    init.add_argument("--font",choices=["gbt_shx","ttf_fangsong"],default="gbt_shx")
    draw=commands.add_parser("draw",help="Auto-detect STEP, draw and independently replay")
    draw.add_argument("step",type=Path)
    draw.add_argument("--number",required=True)
    draw.add_argument("--name",required=True)
    draw.add_argument("--view-policy",choices=["auto",*DIRECTIONS])
    draw.add_argument("--font",choices=["gbt_shx","ttf_fangsong"],default="gbt_shx")
    draw.add_argument("--plan-only",action="store_true")
    commands.add_parser("capabilities")
    commands.add_parser("example").add_argument("--template",choices=["round","plate"],default="round")
    args=cli.parse_args()
    if args.command=="example":
        print(json.dumps(dict(schema_version=1,task="author",job_id="PART-001",template=args.template,
            source=dict(step="part.step"),drawing=dict(number="GB-001",name="定位板" if args.template=="plate" else "连接法兰")),
            indent=2,ensure_ascii=False))
        return 0
    if args.command=="capabilities":
        from delivery_policy import plan
        policies={font:plan(task="author",target="autocad",template="round",font=font)
                  for font in ("gbt_shx","ttf_fangsong")}
        print(json.dumps(dict(schema_version=1,template=PROTOCOL,plate=dict(template="plate",protocol="through-plate-1",
            geometry="Z through, complete up to 4x4 or sparse up to 2x2, two diameters max, one per column",required_checks=[
                "plate_complete" if k=="round_dimensions" else k for k in CHECKS]),paper="A3",scale="1:1",
            automatic=dict(command="draw",preview="--plan-only",replay=True),view_policy=dict(round=["auto",*DIRECTIONS],plate=["fixed"]),projection="first_angle",formats=["dwg","dxf","pdf"],backend="AutoCAD",
            geometry="single Z-axis flat disk, optional center bore and one equal through-hole ring",
            profiles={k:{a:v[a] for a in ("preflight","blockers","gaps")} for k,v in policies.items()},
            required_checks=CHECKS,acceptance="UNVERIFIED"),ensure_ascii=False,indent=2))
        return 0
    try:
        if args.command=="init":
            print(json.dumps(initialize(args.step,args.number,args.name,args.template,args.view_policy,args.font),
                             ensure_ascii=False))
            return 0
        if args.command=="draw":
            from job_auto import draw as automatic
            output=automatic(args.step,args.number,args.name,args.view_policy,args.font,args.plan_only)
        else:
            output=execute(args.file,"validate" if args.command=="validate" else "plan")
        if args.command=="run" and output["planning"]=="READY":
            output=run(args.file,output)
        elif args.command=="review" and output["planning"]=="READY":
            from job_evidence import replay
            output=replay(args.file,output,args.run_dir,save)
    except Exception as exc:
        output=dict(status="BLOCKED",reason=str(exc),delivery="UNVERIFIED")
    print(json.dumps(output,ensure_ascii=False,allow_nan=False,indent=2))
    state=output.get("status",output.get("planning","VALID"))
    return 0 if state in ("READY","VALID","CLEAR_SCOPED") else 1 if state in ("PARTIAL","REVIEW") else 2


if __name__=="__main__":
    raise SystemExit(main())