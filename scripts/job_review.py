"""Postflight from newly read STEP sections, drawing files and native evidence."""
import math
from _common import require, sha, strict_json
from section_probe import sections
from job_native import verify_dimensions


def targets(source,views,rotation_z=0.):
    circles,lo,hi=sections(source,rotation_z)
    x,y,r=circles[0]
    ox,oy=views[0]["offset"]
    dx,dz=views[1]["offset"]
    require(ox==dx and all(v["scale"]==1 for v in views),"unaligned views")
    frame=[x+dx-r,lo+dz,x+dx+r,hi+dz]
    features=[dict(id="disk",center=[x+ox,y+oy],radius=r)]
    sizes=dict(outer=2*r,thickness=hi-lo)
    holes=[]
    for n,(u,v,s) in enumerate(circles[1:]):
        key=f"section-{n}"
        center=[u+ox,v+oy]
        distance=math.hypot(u-x,v-y)
        if distance<1e-5:
            sizes["center"]=2*s
        else:
            sizes.update(member=2*s,pitch=2*distance)
            features.append(dict(id=key,center=center,radius=s))
        holes.append(dict(id=key,diameter_mm=2*s,end=dict(center=center,scale=1),
            profiles=[dict(view="front",axis="y",center=u+dx,scale=1,spans=[[lo+dz,hi+dz]])]))
    cfg=dict(views=views,round_dimensions=True)
    if rotation_z:
        cfg["rotation_z"]=rotation_z
    if holes:
        cfg["through_holes"]=holes
    return cfg,features,frame,sizes


def verify_receipt(row,plan,paths,sizes):
    require(row["readonly_reopen"] is True and row["source_sha256"]==plan["source_sha256"]
            and row["code"]==plan["job"]["drawing"]["number"] and row["title_verified"] is True
            and row["font_profile"]==plan["job"]["lettering"]["profile"],"receipt identity")
    require(row["sha256"]=={p.name:sha(p) for p in paths},"stale files")
    verify_dimensions(row["dims"],row["targets"],sizes)
    from drawing_fonts import resolve
    spec = resolve(row["font_profile"])
    values = {item[0]:item[-1] for item in row["dims"]}
    for role,handle in row["targets"].items():
        override = plan["layout"]["placements"][role]["override"] or ""
        require(values[handle]==override.replace("%%c",spec.diameter),"native override: "+role)
    return True


def parallel_printed(printed, fixed):
    # The pitch circle shares the layer. A tessellated chord near a hole
    # is not evidence for an axis, even if both ends lie in its tolerance band.
    lines,ink=printed
    return [(a,b) for a,b in lines if abs(a[fixed]-b[fixed])<1e-5],ink


def hole_axis(printed,fixed,center,low,high,origin):
    """Separate a quantized pitch chord at a tangent from a complete cross."""
    from plate_axes import _chain
    lines,ink = printed
    free = 1-fixed
    # Only the tangent to the pitch circle can coincide with this mark.
    if abs(center[free]-origin[free])>1e-5:
        return _chain(printed,fixed,center,low,high,cross=True)
    radius = math.dist(center,origin)
    spans = []
    for a,b in lines:
        if max(abs(z[fixed]-center[fixed]) for z in (a,b))>.15:
            continue
        lo,hi = sorted((a[free],b[free]))
        if lo<high-.15 and hi>low+.15:
            spans.append((lo,hi,a,b))
    starts = [a[fixed] for lo,hi,a,b in spans if abs(lo-low)<=.15]
    ends = [b[fixed] for lo,hi,a,b in spans if abs(hi-high)<=.15]
    if len(starts)!=1 or len(ends)!=1 or abs(starts[0]-ends[0])>1e-5:
        return False
    # Require one constant printed coordinate, including both outer dashes.
    axis = [(a,b) for _,_,a,b in spans if abs(a[fixed]-starts[0])<=1e-5]
    if not _chain((axis,ink),fixed,center,low,high,cross=True):
        return False
    for lo,hi,a,b in spans:
        if (a,b) in axis:
            continue
        # A separate short chord must follow the pitch circle AND overlap
        # actual axis ink. Never use it to complete a missing dash.
        mid = tuple((x+y)/2 for x,y in zip(a,b))
        if any(abs(math.dist(p,origin)-radius)>.08 for p in (a,mid,b)):
            return False
        if not any(min(x[free],y[free])<hi and max(x[free],y[free])>lo for x,y in axis):
            return False
    return True


def inspect_axes(snapshot,features,frame,doc):
    from plate_axes import printed_axes, _chain
    from plate_binding import CENTER, _center_lines
    from pitch_marks import _thin
    from section_probe import axis_spans
    entities=snapshot.normalized.entities
    strokes=_center_lines(entities,snapshot.layers)
    objects={dict(e["tags"])[5]:e for e in entities
             if e["kind"]=="LINE" and dict(e["tags"]).get(8)==CENTER}
    printing=printed_axes(doc,straight_only=True)
    circles=[(*f["center"],f["radius"]) for f in features]
    rows=[]
    for kind,fixed,line in axis_spans(circles[0],circles[1:],frame[1],frame[3]):
        candidates=[key for key,a,b in strokes if min(math.dist((*a,*b),line),
                    math.dist((*b,*a),line))<1e-5]
        center=[(a+b)/2 for a,b in zip(line[:2],line[2:])]
        low,high=line[1-fixed],line[3-fixed]
        issues=[]
        if len(candidates)!=1 or not _thin(objects[candidates[0]],snapshot.layers,True):
            issues.append("CENTER_ENTITY")
        straight=parallel_printed(printing,fixed)
        ok=(hole_axis(straight,fixed,center,low,high,circles[0][:2]) if kind=="hole"
            else _chain(straight,fixed,center,low,high,cross=kind!="front"))
        if not ok:
            issues.append("CENTER_PRINT")
        rows.append(dict(kind=kind,center=center,fixed=fixed,span_mm=[low,high],
                         handles=candidates,issues=issues))
    # Reject additional linework in the view, including overlapping local/global axes.
    used=[k for row in rows for k in row["handles"]]
    for key,e in objects.items():
        t=dict(e["tags"])
        if not all(235<=float(t[i])<=415 and 5<=float(t[i+10])<=61 for i in (10,11)):
            if used.count(key)!=1:
                rows.append(dict(kind="unassigned",handles=[key],issues=["EXTRA_AXIS"]))
    return rows


def frame_clearance(paths):
    """Minimum white gap to the four printed frame strokes, in paper mm."""
    from print_coverage import PT
    frames = [p for p in paths if (p.get("layer") or "").startswith("11_")
              and abs(p["rect"].width/PT-390)<.15 and abs(p["rect"].height/PT-287)<.15]
    if len(frames)!=1:
        return None
    frame, = frames
    rect = frame["rect"]
    gaps = []
    for path in paths:
        if not (path.get("layer") or "").startswith(("01_","03_","04_","07_")):
            continue
        b = path["rect"]
        gap = min(b.x0-rect.x0,b.y0-rect.y0,rect.x1-b.x1,rect.y1-b.y1)
        gaps.append((gap-(frame["width"]+(path.get("width") or 0))/2)/PT)
    return min(gaps,default=None)


def centring_clearance(paths):
    """Measure straight strokes, bounding non-linear paths conservatively."""
    from print_coverage import PT
    from shapely.geometry import box,LineString
    marks = []
    for x,y in ((25,148.5),(415,148.5),(210,5),(210,292)):
        horizontal = y==148.5
        hits = []
        for p in paths:
            if not (p.get("layer") or "").startswith("11_"):
                continue
            b = p["rect"]
            if (abs((b.x0+b.x1)/2/PT-x)<.15 and abs((b.y0+b.y1)/2/PT-y)<.15
                    and abs(b.width/PT-(10 if horizontal else 0))<.15
                    and abs(b.height/PT-(0 if horizontal else 10))<.15):
                hits.append((box(*b),p["width"]/2))
        if len(hits)!=1:
            return None
        marks.extend(hits)
    gaps = []
    for p in paths:
        if (p.get("layer") or "").startswith(("01_","03_","04_","07_")):
            items = p.get("items",[])
            shapes = ([LineString([tuple(a),tuple(b)]) for _,a,b in items]
                      if items and all(i[0]=="l" for i in items) and p.get("type")=="s"
                      else [box(*p["rect"])])
            gaps.extend((line.distance(shape)-radius-(p.get("width") or 0)/2)/PT
                        for line,radius in marks for shape in shapes)
    return min(gaps,default=None)


def finish_quality(quality,plate,pdf,placements,clearance,mark_gap):
    """Pitch-side samples cannot clear the opposite margin extension."""
    if plate and quality["opposite_witnesses"]:
        from job_quality import visible_breaks
        samples=visible_breaks(pdf,placements)
        quality["visible_gap_samples"]=samples
        if samples:
            for joint in quality["opposite_witnesses"]:
                quality["warnings"].append(dict(reason="CHECK_MARGIN_AXIS",
                                                center=joint["center"],roles=joint["roles"]))
        else:
            quality["warnings"].append(dict(reason="CHECK_SHARED_AXES"))
    quality.update(status="REVIEW" if quality["warnings"] else "CLEAR_SCOPED",
                   scope="PLATE_BLOCKS" if plate else "PITCH_TANGENCY",
                   frame_gap_mm=clearance,centring_gap_mm=mark_gap)


def review(plan,src,dxf,out,save):
    import fitz
    from sheet_snapshot import SheetSnapshot
    from review_sheet import review as audit
    from render_inspection import render_pdf
    receipt=dxf.with_name("native_readback.json")
    pdf=dxf.with_suffix(".pdf")
    dwg=dxf.with_suffix(".dwg")
    files=dict(step=src,dxf=dxf,pdf=pdf,dwg=dwg,native_receipt=receipt)
    snapshot=SheetSnapshot.capture(files,"gb_skill",None)
    require(sha(src)==plan["source_sha256"],"changed STEP")
    from job_orientation import verify_policy
    verify_policy(plan)
    plate = plan["template"]=="plate"
    if plate:
        from plate_probe import targets as plate_targets
        cfg,features,frame,sizes=plate_targets(src,plan["views"])
    else:
        cfg,features,frame,sizes=targets(src,plan["views"],plan.get("rotation_z",0.))
    checks=out/"checks.json"
    save(checks,cfg)
    font=plan["job"]["lettering"]["profile"]
    report,_=audit(dxf,step=src,checks=checks,native_receipt=receipt,profile="gb_skill",font_profile=font)
    save(out/"sheet.json",report)
    failures=[]
    required=["projection","model","plate_complete" if plate else "round_dimensions","strict","lettering","print","layout"]
    if "through_holes" in cfg:
        required.append("through_holes")
    for key in required:
        if report["checks"].get(key,{}).get("status")!="CLEAR_SCOPED":
            failures.append(key)
    with fitz.open(pdf) as doc:
        require(len(doc)==1,"single page required")
        from round_layout import GAP
        paths = doc[0].get_drawings()
        clearance = frame_clearance(paths)
        mark_gap = centring_clearance(paths)
        if mark_gap is None or mark_gap<GAP:
            failures.append("centring_ink_gap")
        if clearance is None or clearance<GAP:
            failures.append("frame_ink_gap")
        if plate:
            from plate_axes import inspect_axes as plate_axes
            axes=plate_axes(snapshot,features,frame,doc)
        else:
            axes=inspect_axes(snapshot,features,frame,doc)
    if not axes or any(a["issues"] for a in axes):
        failures.append("axes")
    native=strict_json(receipt)
    row,=native["sheets"]
    quality = dict(status="UNVERIFIED")
    try:
        verify_receipt(row,plan,[dwg,dxf,pdf],sizes)
        require(native["PDFSHX"][0]==native["PDFSHX"][1],"PDFSHX restore")
        if plate:
            observed=report["checks"]["plate_complete"]["result"]
            mapping={q["intent"]:q["handle"] for q in observed["face"]["observations"]}
            for role,key in (("member","diameter"),("thickness","thickness")):
                mapping[role],=observed[key]["handles"]
            if "member.2" in sizes:
                mapping["member.2"],=observed["diameter.2"]["handles"]
        else:
            observed=report["checks"].get("round_dimensions",{}).get("result",{}).get("dimensions",{})
            mapping={k:v["handle"] for k,v in observed.items()}
        require(mapping==row["targets"],"dimension role mapping")
        import job_quality
        if plate:
            quality=job_quality.plate(plan,snapshot.normalized,mapping,features,
                                      cfg["plate_complete"]["origin"])
        else:
            quality=dict(warnings=job_quality.round_warnings(features))
        finish_quality(quality,plate,pdf,plan["layout"]["placements"],clearance,mark_gap)
        if "score" in plan["layout"]:
            quality["estimate"]=plan["layout"]["score"]
    except (ValueError,KeyError,TypeError) as exc:
        quality=dict(status="REVIEW",reason=str(exc))
        failures.append("native_readback: "+str(exc))
    crops={}
    for key,p in plan["layout"]["placements"].items():
        xs,ys=zip(*p["envelope"])
        crops[key]=(min(xs)-12,min(ys)-12,max(xs)+12,max(ys)+12)
    images=render_pdf(pdf,out/"inspection",dpi=145,crop_dpi=300,crops=crops)
    require(set(crops)|{"full","titleblock"} <= set(images),"incomplete inspection")
    snapshot.verify()
    status="REVIEW" if failures or report["status"]=="REVIEW" else report["status"]
    return dict(status=status,delivery="PARTIAL" if status=="CLEAR_SCOPED" else status,
                failures=failures,scope="A3_PLATE_NOMINAL" if plate else "A3_ROUND_NOMINAL",native=receipt.name,
                actual_checks={k:report["checks"].get(k,{}).get("status","MISSING") for k in required},
                axes=axes,frame_ink_gap_mm=clearance,centring_gap_mm=mark_gap,
                sections_mm=sizes,quality=quality,visual_inspection="UNVERIFIED",
                images=sorted(images),unaudited_roles=report.get("unaudited_roles"))
