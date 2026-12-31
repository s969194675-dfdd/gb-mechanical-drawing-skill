"""Check A3 inner frame and 1:1 circular contour spans without fitting the page."""
import argparse
import json
import math
from pathlib import Path

from _common import require, sha
from drawing_fonts import BUILTINS
from drawing_io import open_pdf
from exchange_check import sheet, compare

MM = 25.4/72
TOL = .10  # Diagnostic paper mm per span, not a manufacturing tolerance.
FRAME = (25, 5, 415, 292)


def _round(items, rect):
    """Require a contiguous, closed, single turn of chords or cubics."""
    if not items or any(e[0] not in ("l", "c") for e in items):
        return False
    cx, cy = (rect.x0+rect.x1)/2, (rect.y0+rect.y1)/2
    radius = (rect.width+rect.height)/4
    points = []
    previous = items[-1][-1]
    for part in items:
        if math.dist(previous, part[1])*MM > .01:
            return False
        previous = part[-1]
        if part[0] == "l":
            points.append(part[1])
            points.append(tuple((a+b)/2 for a,b in zip(*part[1:])))
        else:
            for n in range(12):
                t = n/12
                s = 1-t
                points.append(tuple(a*s**3+3*b*s*s*t+3*c*s*t*t+d*t**3
                                    for a,b,c,d in zip(*part[1:])))
    if any(abs(math.hypot(x-cx,y-cy)-radius)*MM > .08 for x,y in points):
        return False
    angles = [math.atan2(y-cy, x-cx) for x,y in points]
    steps = [math.remainder(b-a,math.tau) for a,b in zip(angles,angles[1:]+angles[:1])]
    return (max(map(abs,steps)) < .35 and abs(abs(sum(steps))-math.tau) < .001
            and abs(sum(map(abs,steps))-math.tau) < .001)


def _frame(items, rect):
    if len(items) != 1 or items[0][0] not in ("re", "qu"):
        return False
    if items[0][0] == "re":
        return True
    return set(map(tuple,items[0][1])) == {(x,y) for x in (rect.x0,rect.x1) for y in (rect.y0,rect.y1)}


def inspect_page(page, circles):
    require(not page.rotation and page.cropbox == page.mediabox and page.rect.x0 == page.rect.y0 == 0,
            "cropped or rotated page")
    require(circles, "missing contour truth")
    issues, spans = [], []
    page_mm = [page.rect.width*MM, page.rect.height*MM]
    if any(abs(a-b) > MM for a,b in zip(page_mm, (420,297))):
        issues.append("MEDIA_SIZE")
    found = []
    for path in page.get_drawings():
        if (path["type"] != "s" or path.get("color") != (0.,0.,0.)
                or path.get("stroke_opacity") != 1 or path.get("dashes") != "[] 0"
                or abs(path["width"]*MM-.5) > .01):
            continue
        rect = path["rect"]
        items = path["items"]
        if _frame(items, rect):
            if rect.width*MM < 300:
                continue
            kind = "frame"
        elif _round(items, rect):
            kind = "circle"
        else:
            continue
        found.append((kind, (rect.x0*MM, (page.rect.height-rect.y1)*MM,
                             rect.x1*MM, (page.rect.height-rect.y0)*MM), path["width"]*MM))
    targets = [("frame",FRAME)] + [("circle",(x-r,y-r,x+r,y+r)) for (x,y),r in circles]
    for kind, bounds in targets:
        x,y,u,v = bounds
        choices = [(k,b,width) for k,b,width in found if k==kind and
                   (kind=="frame" or math.hypot((b[0]+b[2]-x-u)/2,(b[1]+b[3]-y-v)/2)<1
                    and abs(b[2]-b[0]-(u-x))<1)]
        if len(choices)!=1:
            issues.append("MISSING_OR_AMBIGUOUS_"+kind.upper())
            continue
        found.remove(choices[0])
        _, b, width = choices[0]
        if min(b[0],b[1],page_mm[0]-b[2],page_mm[1]-b[3]) < width/2:
            issues.append("CLIPPED")
        if any(abs(i-j)>TOL for i,j in zip(b,bounds)):
            issues.append("POSITION")
        drift = [b[2]-b[0]-(u-x),b[3]-b[1]-(v-y)]
        if any(abs(q)>TOL for q in drift):
            issues.append("SCALE")
        spans.append(dict(kind=kind, expected=bounds, actual=b, delta_mm=drift, width_mm=width))
    if found:
        issues.append("EXTRA_OR_DISPLACED")
    return dict(scope="A3_FRAME_AND_CIRCLES_ONLY", status="REVIEW" if issues else "CLEAR_SCOPED",
                page_mm=page_mm, spans=spans, tolerance_mm=TOL, issues=sorted(set(issues)))


def media_hypothesis(report):
    """Predict a uniform fit from integer point media only, without fitting any contours."""
    width,height = report["page_mm"]
    if (report["issues"] != ["POSITION","SCALE"] or len(report["spans"]) < 2
            or abs(width/MM-1190) > 1e-5 or abs(height/MM-841) > 1e-5):
        return None
    ratio = height/297
    dx = (width-420*ratio)/2
    residuals = []
    for span in report["spans"]:
        predicted = [x*ratio+offset for x,offset in zip(span["expected"], (dx,0,dx,0))]
        residuals.extend(abs(a-b) for a,b in zip(span["actual"], predicted))
    if not max(residuals) <= .01:
        return None
    return dict(status="REVIEW", model="1190x841pt_centered_height_fit",
                predicted_scale=ratio, max_residual_mm=max(residuals))


def inspect(reference, pdf, profile):
    digests = [sha(reference),sha(pdf)]
    truth = sheet(reference, profile, True)
    compare(truth,truth,profile,final=True)
    circles = [shape for kind,layer,shape in truth[0].elements()
               if kind=="CIRCLE" and layer=="01_粗实线_轮廓"]
    with open_pdf(pdf) as doc:
        require(len(doc)==1, "single sheet required")
        report = inspect_page(doc[0],circles)
    require(digests==[sha(reference),sha(pdf)], "changed input")
    hypothesis = media_hypothesis(report)
    if hypothesis:
        report["media_hypothesis"] = hypothesis
    return dict(report,reference_sha256=digests[0],pdf_sha256=digests[1])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference",type=Path)
    parser.add_argument("pdf",type=Path)
    parser.add_argument("--profile",choices=BUILTINS,required=True)
    try:
        result = inspect(**vars(parser.parse_args()))
    except Exception as exc:
        result = dict(status="UNVERIFIED",reason=str(exc))
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    raise SystemExit({"CLEAR_SCOPED":0,"REVIEW":1,"UNVERIFIED":2}[result["status"]])
