"""Plate-face linear annotations in paper mm. Preflight before native emission."""
from _common import finite, require
from dimension_layout import _box, _build_candidates, _compatible, plan_dimensions
from drawing_profile import text_envelope
from plate_intent import plate_intent


def nominal(value):
    return f"{value:.2f}".rstrip("0").rstrip(".")


def envelope(text, height):
    tags = [(1,text),(10,"0"),(20,"0"),(40,str(height)),(71,"5")]
    left,_,right,_ = text_envelope(tags).bounds
    return right-left, height


def _rails(d, offsets, frame, obstacles, gap, size, style):
    """Keep feasible preferred tracks, replace blocked slots inside the same band."""
    side = d["side"]
    edge = d["boundary"]
    vertical = d["edge"]["axis"] == "Y"
    axis = 0 if vertical else 1
    preferred = [edge+side*r for r in offsets]
    lo, hi = sorted((preferred[0], preferred[-1]))
    head = style["arrow"]/5
    text = size[1]+style["text_gap"]
    before, after = (text, head) if vertical else (head, text)
    before = max(before, style["extension"] if side < 0 else 0.)
    after = max(after, style["extension"] if side > 0 else 0.)
    cuts = {lo,hi,frame[axis]+before,frame[axis+2]-after}
    for ob in obstacles:
        cuts.update((ob[axis]-gap-after,ob[axis+2]+gap+before))
    cuts = sorted(x for x in cuts if lo <= x <= hi)
    mids = [(a+b)/2 for a,b in zip(cuts,cuts[1:])]
    return preferred, sorted(mids+cuts, key=lambda x:abs(x-edge))


def plan(intent, frame, obstacles, *, measure=None, offsets=(10.,20.,30.), gap=.8,
         budget=20000, height=3.5, text_gap=1., extension=2.5, arrow=3.):
    """Use measured text if provided. Never shrink estimates to obtain a fit."""
    frame = _box(frame,"frame")
    obstacles = [_box(q,"keepout") for q in obstacles]
    gap = finite(gap)
    offsets = [finite(q) for q in offsets]
    height = finite(height)
    style = dict(text_gap=finite(text_gap),extension=finite(extension),arrow=finite(arrow))
    require(0 < len(offsets) <= 32 and offsets==sorted(set(offsets)) and offsets[0]>=1, "offsets")
    require(type(budget) is int and budget>0 and gap>=0 and min(height,*style.values())>0,"layout limits")
    limit = 10 if any(d["edge"]["id"].endswith((".step1",".step2")) for d in intent["dimensions"]) else 6
    require(0<len(intent["dimensions"])<=limit, "plate dimensions")
    joints = set()
    if limit==10:
        pts = {tuple(h["center"]) for h in intent["features"]}
        if len(pts)==4 and any(len({p[i] for p in pts})==1 for i in (0,1)):
            joints = pts
    widths, measured, requests, chosen, fallback = {}, {}, [], [], False
    for d in intent["dimensions"]:
        edge = d["edge"]
        label = nominal(edge["value"])
        if label not in widths:
            w,h = envelope(label,height)
            if measure is not None:
                actual_w, actual_h = map(finite,measure(label,height))
                require(min(actual_w,actual_h)>0,"invalid text measurement")
                measured[label] = [actual_w,actual_h]
                w,h = max(w,actual_w),max(h,actual_h)
            widths[label] = [w,h]
        size = widths[label]
        preferred, alternatives = _rails(d,offsets,frame,obstacles,gap,size,style)
        row = dict(id=edge["id"],a=d["start"],b=d["end"],vertical=edge["axis"]=="Y",
                   text_size=size,rails=preferred)
        def domain(rails):
            return _build_candidates(dict(row,rails=rails),frame,obstacles,gap,**style)[1]
        possible = domain(preferred)
        if len(possible)<len(preferred) and alternatives:
            pool = domain(list(dict.fromkeys(preferred+alternatives)))
            if len(pool)>len(possible):
                row["rails"] = [q.loc[0 if row["vertical"] else 1] for q in pool[:len(preferred)]]
                possible = domain(row["rails"])
        requests.append(row)
        if not fallback:
            choice = next((q for q in possible if all(_compatible(q,p,gap,strict_crossings=True,joints=joints)
                                                        for p in chosen)),None)
            if choice is None:
                fallback = True
            else:
                chosen.append(choice)
    if len(chosen)>budget or (fallback and len(chosen)>=budget):
        result = dict(status="BUDGET",method="local",placements=[],explored=budget)
    elif not fallback:
        result = dict(status="OK",method="local",explored=len(chosen),placements=[
            dict(id=r["id"],loc=c.loc,text_box=list(c.tbox),segments=c.raw_segs,rank=c.rank)
            for r,c in zip(requests,chosen,strict=True)])
    else:
        result = plan_dimensions(requests,frame,obstacles,gap=gap,budget=budget-len(chosen),
                                 strict_crossings=True,_joints=joints,**style)
        result["explored"] += len(chosen)
        result["method"] = "bounded_search"
    result.update(requests=requests,text_sizes=widths,measured_mm=measured,
                  text_source="measured_with_estimate_floor" if measure else "estimated",
                  step_sha256=intent["step_sha256"],scope=intent["scope"])
    return result


def place(draw, step, origin, frame, obstacles, scale_denom=1., *, offsets=(10.,20.,30.),
          gap=.8, budget=20000):
    """Derive fresh intent, measure in this document, then emit a complete plan."""
    intent = plate_intent(step,origin,scale_denom)
    reserved = list(obstacles)+list(getattr(draw,"_section_keepouts",()))
    result = plan(intent,frame,reserved,measure=draw.measure_dimension_text,offsets=offsets,
                  gap=gap,budget=budget,height=draw.dim_txt,text_gap=draw.dim_gap,
                  extension=draw.dim_exe,arrow=draw.dim_asz)
    if result["status"]=="OK":
        for req,p in zip(result["requests"],result["placements"],strict=True):
            obj = draw.dim_linear(req["a"],req["b"],p["loc"],scale_denom,vertical=req["vertical"])
            p["handle"] = str(obj.Handle)
    return result
