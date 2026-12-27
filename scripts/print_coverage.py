"""Sample normalized outlines against displayed print vectors and final ink."""
import math

import fitz
from shapely import STRtree
from shapely.geometry import LineString

import drawing_profile as dp
from drawing_io import get_tag

PT = 72 / 25.4


class Ink:
    """Bounded gray raster, in displayed paper coordinates, excluding annotations."""

    def __init__(self, page):
        if not 0 < page.rect.get_area() <= 16_000_000:
            raise ValueError("unsupported PDF extent")
        scale = min(2., math.sqrt(18_000_000 / page.rect.get_area()))
        self.pixels = page.get_pixmap(matrix=fitz.Matrix(scale, scale),
                                      colorspace=fitz.csGRAY, annots=False)
        self.scale = PT * scale
        self.height = page.rect.height / PT

    def at(self, xy, radius=.22):
        x, y = xy
        p = self.pixels
        i, j = int(x*self.scale), int((self.height-y)*self.scale)
        r = max(1, round(radius*self.scale))
        left, right = max(0, i-r), min(p.width, i+r+1)
        if left >= right:
            return False
        data = p.samples_mv
        return any(min(data[row*p.stride+left:row*p.stride+right]) < 200
                   for row in range(max(0, j-r), min(p.height, j+r+1)))


def visible(path, kind):
    color = path.get("fill" if kind == "fill" else "color")
    return bool(color and min(color) < .95 and (path.get(kind+"_opacity") or 0) > 0)


def segments(items):
    for item in items:
        if item[0] in ("l", "c"):
            yield tuple(item[1:])
        elif item[0] in ("re", "qu"):
            q = item[1]
            corners = ([q.tl, q.tr, q.br, q.bl] if item[0] == "re"
                       else [q.ul, q.ur, q.lr, q.ll])
            yield from zip(corners, corners[1:] + corners[:1])


def _trace(points, page):
    points = [q * page.rotation_matrix for q in points]
    if len(points) == 4:
        a, b, c, d = points
        points = [a*(1-u)**3 + b*(3*u*(1-u)**2) + c*(3*u*u*(1-u)) + d*u**3
                  for u in (i/32 for i in range(33))]
    return LineString((q.x/PT, (page.rect.height-q.y)/PT) for q in points)


def registration(page, entities, profile, layers):
    """Gross mismatch guard, not complete geometric verification."""
    paths, _, bands, _ = dp.pdf_vectors(page, profile)
    lines = [_trace(seg, page) for p in paths
             if visible(p, "stroke") and dp.pdf_path_matches_role(
                 p, profile, "contour", stroke_bands=bands)
             for seg in segments(p["items"])]
    tree = STRtree(lines)
    ink = Ink(page)
    tested = matched = printed = 0
    missed = []
    absent = []
    for ent in entities:
        tags = ent["tags"]
        if (int(get_tag(tags, 60, 0)) or int(get_tag(tags, 67, 0))
                or not profile.entity_has_role(ent, "contour", layer_table=layers)):
            continue
        curve = dp.entity_curve(ent["kind"], tags)
        if curve is None or curve.length < 2:
            continue
        previous = matched
        for u in (.12, .31, .5, .69, .88):
            pt = curve.interpolate(u, normalized=True)
            tested += 1
            if tree.query(pt, predicate="dwithin", distance=.55).size:
                matched += 1
                if ink.at((pt.x, pt.y), .45):
                    printed += 1
                    continue
            if len(missed) < 8:
                missed.append([round(pt.x, 2), round(pt.y, 2)])
        if previous == matched and len(absent) < 8:
            absent.append(get_tag(tags, 5, "?"))
    rule = None
    if not tested:
        rule = "OUTLINE_UNVERIFIED"
    elif absent or matched < .7 * tested:
        rule = "PDF_REGISTRATION"
    elif printed < .7 * tested:
        rule = "PDF_INK_COVERAGE"
    return dict(samples=tested, vector_hits=matched, ink_hits=printed,
                missed_mm=missed, absent_handles=absent, rule=rule, tolerance_mm=.55, minimum_fraction=.7)
