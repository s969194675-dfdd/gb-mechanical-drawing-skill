"""Printed vector evidence for the A3 GB_FS SHX pair at 3.5 mm."""
import math

from dimension_print import LAYER
from drawing_io import pdf_paths
from plate_intent import _pt
from print_coverage import PT


def _ring(curves):
    """Four connected cubic quadrants. Validate the intermediate ink too."""
    if len(curves)!=4 or any(part[0]!="c" for part in curves):
        return None
    if any(math.dist(a[-1],b[1])>.01 for a,b in zip(curves,curves[1:]+curves[:1])):
        return None
    ends = [part[1] for part in curves]
    x,y = (sum(values)/4 for values in zip(*ends))
    def point(p):
        return ((p[0]-x)/.614,(p[1]-y)/.868)
    for _,a,b,c,d in curves:
        u,v = point(a),point(d)
        if abs(u[0]*v[0]+u[1]*v[1])>.08:
            return None
        for step in range(5):
            t = step/4
            s = 1-t
            sample = tuple(s**3*i+3*s*s*t*j+3*s*t*t*k+t**3*l
                           for i,j,k,l in zip(a,b,c,d))
            if abs(math.hypot(*point(sample))-1)>.06:
                return None
    return x,y


def _stroke_pair(paths, position):
    rings,slashes = [],[]
    for parts in paths:
        center = _ring(parts)
        if center and math.dist(center,position)<.85:
            rings.append(center)
        if len(parts)==1 and parts[0][0]=="l":
            a,b = sorted(parts[0][1:],key=lambda pt:pt[1])
            if (.50<b[0]-a[0]<.72 and 2.52<b[1]-a[1]<2.73):
                mid = tuple((i+j)/2 for i,j in zip(a,b))
                if math.dist(mid,position)<.85:
                    slashes.append(mid)
    return len(rings)==len(slashes)==1 and math.dist(rings[0],slashes[0])<.10


def printed(page,label):
    # PDFSHX search text is invisible. Bind it to the native MTEXT and
    # independently require a black plotted ring and a crossing diagonal.
    x,y = _pt(label,10)
    u,v = _pt(label,11) if 11 in label else (1.,0.)
    if not abs(math.hypot(u,v)-1)<1e-5:
        return False
    def local(pt):
        dx,dy = pt[0]/PT-x,(page.rect.height-pt[1])/PT-y
        return dx*u+dy*v,dy*u-dx*v
    def middle(rect):
        return local(((rect[0]+rect[2])/2,(rect[1]+rect[3])/2))
    expected = label[1].replace("%%c","∅")
    hits = []
    for span in page.get_texttrace():
        if math.hypot(*middle(span["bbox"]))>1.1:
            continue
        if (span["type"]!=3 or math.dist(span["dir"],(u,-v))>.02 or
                "".join(chr(c[0]) for c in span["chars"])!=expected):
            return False
        hits.extend(middle(c[3]) for c in span["chars"] if c[0]==8709)
    if len(hits)!=1:
        return False
    strokes = []
    for path in pdf_paths(page):
        if (path.get("layer")!=LAYER or path.get("type")!="s"
                or path.get("stroke_opacity")!=1 or path.get("color")!=(0.,0.,0.)
                or path.get("dashes")!="[] 0"
                or math.dist(middle(path["rect"]),hits[0])>1):
            continue
        # The PDF reader reports the largest component of the rotated
        # curve transform. The slash is a line in page coordinates.
        factor = max(abs(u),abs(v)) if len(path["items"])==4 else 1.
        if (abs(path["width"]/PT/factor-.254)<=.01
                and all(q[0] in ("c","l") for q in path["items"])):
            strokes.append([(q[0],*(local(pt) for pt in q[1:])) for q in path["items"]])
    return _stroke_pair(strokes,hits[0])
