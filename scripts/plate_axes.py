"""Axis evidence for the native aligned two-view through-plate template."""
import math

import fitz

from drawing_io import pdf_paths
from plate_binding import CENTER, _center_lines, _span
from plate_intent import EPS, _unique, _visible
from print_coverage import Ink, PT, visible


class _AxisInk(Ink):
    def __init__(self, page):
        super().__init__(page)
        self.page = page

    def gap(self, point):
        # A coarse 3x3 neighbourhood can straddle the nearby thick outer edge.
        # Sample only the central 0.10 mm of the gap, at print resolution.
        x, y = point[0]*PT, self.page.rect.height-point[1]*PT
        half = .05*PT
        image = self.page.get_pixmap(clip=fitz.Rect(x-half,y-half,x+half,y+half),
                                     colorspace=fitz.csGRAY, dpi=600, annots=False)
        return bool(image.samples) and min(image.samples) >= 200


def printed_axes(doc, *, straight_only=False):
    """Index thin, actually inked center strokes. Do not borrow dimension witnesses."""
    page = doc[0]
    ink = _AxisInk(page)
    segments = []
    for path in pdf_paths(page):
        if (path.get("layer") != CENTER or not visible(path, "stroke")
                or path.get("dashes") not in (None, "[] 0")
                or not abs(path["width"]/PT-.25) <= .01):
            continue
        # A short, apparently axial chord can belong to a flattened pitch
        # circle. For disk axes only credit a whole, straight source stroke.
        if straight_only and path["rect"].width>1e-5 and path["rect"].height>1e-5:
            continue
        for item in path["items"]:
            if item[0] != "l":
                continue
            a, b = (q * page.rotation_matrix for q in item[1:])
            segments.append(((a.x/PT, (page.rect.height-a.y)/PT),
                             (b.x/PT, (page.rect.height-b.y)/PT)))
    return segments, ink


def _chain(printed, fixed, center, lo, hi, *, cross):
    """Match each dash to this span in paper mm, including visible gaps."""
    segments, ink = printed
    free = 1-fixed
    runs = []
    for p,q in segments:
        if max(abs(z[fixed]-center[fixed]) for z in (p,q)) > .15:
            continue
        a,b = sorted([p[free], q[free]])
        if a < hi-.15 and b > lo+.15:
            runs.append((a,b))
    runs.sort()
    if len(runs) < 3 or len(runs)%2 != 1:
        return False
    if abs(runs[0][0]-lo) > .15 or abs(runs[-1][1]-hi) > .15:
        return False
    def point(t):
        xy = list(center)
        xy[free] = t
        return tuple(xy)
    lengths = [b-a for a,b in runs]
    if min(lengths[::2]) < 1.5*max(lengths[1::2]):
        return False
    if cross and not any(a < center[free] < b for a,b in runs[::2]):
        return False
    for i,(a,b) in enumerate(runs):
        if b-a < .15 or not ink.at(point((a+b)/2), .12):
            return False
        if i and a-runs[i-1][1] < .15:
            return False
    # A solid stroke must not fill the gaps between dashes in the thickness view.
    if not cross and any(not ink.gap(point((v+w)/2))
                         for (_,v),(w,_) in zip(runs, runs[1:])):
        return False
    return True


def inspect_axes(snapshot, features, frame, doc):
    """Two crossing lines per circle, one shared axis per distinct projected column."""
    entities = snapshot.normalized.entities
    layers = snapshot.layers
    printed = printed_axes(doc)
    lines = _center_lines(entities, layers)
    layer = layers.get(CENTER, {})
    rows = []
    columns = {}
    for f in features:
        x,y = f["center"]
        columns.setdefault(x, []).append(f["id"])
        for fixed in (0,1):
            middle = f["center"][1-fixed]
            rows.append(dict(kind="circle", members=[f["id"]], fixed=fixed, center=[x,y],
                             bounds=[middle-f["radius"],middle+f["radius"]]))
    for x, ids in columns.items():
        rows.append(dict(kind="axis", members=ids, fixed=0, center=[x,(frame[1]+frame[3])/2],
                         bounds=[frame[1],frame[3]]))
    by_id = {dict(e["tags"])[5]: e for e in entities
             if e["kind"] == "LINE" and dict(e["tags"]).get(8) == CENTER}
    for row in rows:
        fixed, anchor = row["fixed"], row["center"]
        span = _span(lines, fixed, anchor)
        row["issues"] = issues = []
        if span is None:
            issues.append("MISSING_OR_AMBIGUOUS_CENTER")
            continue
        lo,hi,keys = span
        row.update(handles=keys, span_mm=[lo,hi])
        start,end = row["bounds"]
        if not all(2-EPS <= ext <= 5+EPS for ext in (start-lo, hi-end)):
            issues.append("CENTER_EXTENT")
        for key in keys:
            e = by_id[key]
            _unique(e, {48,370,62,420,440})
            t = dict(e["tags"])
            weight = int(t.get(370,-1))
            factor = float(t.get(48,1))
            if (not _visible(t, layers) or not math.isfinite(factor) or not .08 <= factor <= .45
                    or (layer.get("lw") if weight == -1 else weight) != 25
                    or int(t.get(62,256)) not in (7,256) or 420 in t
                    or int(t.get(440,16777216)) != 16777216):
                issues.append("CENTER_STYLE")
        if not _chain(printed, fixed, anchor, lo, hi, cross=row["kind"]=="circle"):
            issues.append("CENTER_PRINT")
    return rows
