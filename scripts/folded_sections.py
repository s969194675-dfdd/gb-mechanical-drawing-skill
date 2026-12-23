"""Vertical sections in mm. Unfold radial planes and clip free-form local windows."""
from collections import defaultdict
from math import cos, hypot, pi, radians, sin

from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
from shapely import LineString, Point, Polygon, box, line_merge
from shapely.affinity import translate
from shapely.ops import polygonize_full, unary_union, substring

from _common import finite, require
from edge_coverage import compare
import offset_plate as plate
import step_views as sv
import visible_edges as ve


def disk(data):
    width, _, height = data["size"]
    return plate.solid(data, blank=BRepPrimAPI_MakeCylinder(width/2, height).Shape())


def identify(body):
    """Reject extra features, eccentric stock and bores opening at the rim."""
    outer, bores = [], defaultdict(list)
    centers = {}
    for c in sv.cylinders(body, precise_origin=True, precise_dimensions=True):
        require(abs(c["axis"][2]) == 1 and abs(c["angle"]-2*pi) < 1e-5, "full Z cylinders only")
        raw = c["origin"][:2]
        x, y = (round(v, 6) for v in raw)
        if c["inside"]:
            centers.setdefault((x, y), raw)
            bores[x, y].append((c["r"], c["bounds"][2], c["bounds"][5]))
        else:
            outer.append(c)
    require(len(outer) == 1, "one cylindrical blank required")
    source_radius = outer[0]["r"]
    stock = sv.bounds(body, precise=True)
    radius, height = round(source_radius, 6), round(stock[5], 6)
    require([round(v, 6) for v in stock] == [-radius, -radius, 0, radius, radius, height],
            "center stock on Z at z=0")
    holes, source_holes = [], []
    for (x, y), rows in sorted(bores.items()):
        top, limit = height, radius-hypot(x, y)
        levels, source_levels = [], []
        for row in sorted(rows, reverse=True):
            r, low, high = (round(v, 6) for v in row)
            source_levels.append(row[:2])
            require(high == top and 0 <= low < high and 0 < r < limit, "invalid bore stack")
            levels.append([r, low])
            limit, top = r, low
        holes.append([x, y, levels])
        source_holes.append([*centers[x, y], source_levels])
    data = dict(size=[2*radius, 2*radius, height], holes=holes)
    # Round only for the drawing. Near-coincident cylindrical and plane faces
    # caused by rounding the reference can stall OCC Common or lose its solid.
    diameter = 2*source_radius
    ref = disk(dict(size=[diameter, diameter, stock[5]], holes=source_holes))
    op = sv.BRepAlgoAPI_Common(body, ref)
    require(op.IsDone() and not op.Shape().IsNull() and any(sv.walk(op.Shape(), sv.TopAbs_SOLID))
            and abs(plate.volume(body)+plate.volume(ref)-2*plate.volume(op.Shape())) < .003,
            "unexplained geometry in disk")
    return data


def planes(data, job):
    """(start, end, normal offset, tangent x,y) in developed abscissa. Jogs add no width."""
    r = data["size"][0]/2
    require(isinstance(job, dict) and "kind" in job, "missing section kind")
    kind = job["kind"]
    require(kind in ("rotated", "combined"), "unknown section")
    keys = {"kind", "angle"} | ({"jogs"} if kind == "combined" else set())
    require(set(job) == keys, "unexpected or missing section parameters")
    angle = finite(job["angle"])
    require(10 <= abs(angle) <= 80, "expected signed 10..80 degree bend")
    jogs = job.get("jogs", [])
    require(isinstance(jogs, list) and (kind == "rotated" or jogs), "missing parallel step")
    bands, start = [], -r
    for jog in jogs:
        require(isinstance(jog, (tuple, list)) and len(jog) == 3, "expected [start, end, offset]")
        a, b, y = map(finite, jog)
        require(start+8 <= a < b-8 and b <= -10 and abs(y) >= 8 and hypot(a, y) < r-4,
                "unordered, short or exterior jog")
        bands.extend([(start, a, 0, 1, 0), (a, b, y, 1, 0)])
        start = b
    t = radians(angle)
    return bands + [(start, 0, 0, 1, 0), (0, r, 0, cos(t), sin(t))]


def unfold(data, bands):
    """Only rotate pierced features. No other details are allowed on this stock."""
    radius = data["size"][0]/2
    flat, used = [], set()
    radial = defaultdict(list)
    for x, y, levels in data["holes"]:
        r = levels[0][0]
        matches = []
        for i, (a, b, d, u, v) in enumerate(bands):
            s = x*u + y*v
            if a < s < b and abs(y*u-x*v-d) < 2e-5:
                # Keep short cut symbols (5 at pivot, 2.5 at jogs) clear of hole rims.
                left = 6.5 if a == 0 else (2 if a == -radius else 4)
                right = 6.5 if b == 0 else (2 if b == radius else 4)
                require(a+r+left <= s <= b-r-right, "bore too close to fold or jog")
                matches.append((i, round(s, 6)))
        require(len(matches) == 1, "each bore must be centered on exactly one cutting segment")
        i, s = matches[0]
        require(r >= .75, "bore too small to print at 1:1 (minimum outer diameter 1.5 mm)")
        if bands[i][2] == 0:
            radial[s > 0].append(s)
        used.add(i)
        for (a, b, d, _, _), nxt in zip(bands, bands[1:]):
            if d != nxt[2]:
                jog = LineString([(b, d), (b, nxt[2])])
                require(jog.distance(Point(x, y)) >= r+2, "jog hits bore")
        flat.append([s+radius, 0, levels])
    required = {0, len(bands)-1} | {i for i, row in enumerate(bands) if row[2]}
    require(required <= used, "missing bore on a required segment")
    for row in radial.values():
        row.sort()
        require(all(b-a >= 3.6-1e-6 for a,b in zip(row, row[1:])),
                "radial centers need 3.6 mm for two printed end dashes")
    flat.sort()
    for (x, _, p), (y, _, q) in zip(flat, flat[1:]):
        require(y-x >= p[0][0]+q[0][0]+2-1e-6, "overlapping unfolded features")
    return flat


def folded(body, job):
    data = identify(body)
    w, _, h = data["size"]
    bands = planes(data, job)
    flat = unfold(data, bands)
    paths, material = plate.analytic(data, flat)
    # Cache within this body only. Two disjoint bands may share one cutting plane.
    from functools import lru_cache

    @lru_cache(maxsize=None)
    def slice_at(depth, u, v):
        origin, normal = (0, depth, 0), (v, -u, 0)
        plane = sv.gp_Pln(sv.gp_Pnt(*origin), sv.gp_Dir(*normal))
        op = sv.BRepAlgoAPI_Section(body, plane, True)
        require(op.IsDone(), "failed plane section")

        def project(p):
            return round(p.X()*u+p.Y()*v, 5), round(p.Z(), 6)

        edges = [LineString(sv.line2(c, t0, t1, project)) for c, t0, t1 in sv.edges(op.Shape())]
        regions = []
        for region in sv.polygonize(unary_union(edges)):
            pt = region.representative_point()
            xyz = sv.gp_Pnt(pt.x*u, pt.x*v+depth, pt.y)
            if sv.BRepClass3d_SolidClassifier(body, xyz, 1e-7).State() == sv.TopAbs_IN:
                regions.append(region)
        rear = ve.retained_section(body, (0, 0), 1, origin=origin, normal=normal,
                                   right=(u, v, 0), intersection=op.Shape())
        return regions, rear

    lines, lands = [], []
    for a, b, depth, u, v in bands:
        regions, rear = slice_at(depth, u, v)
        band = box(a, -1, b, h+1)
        lands.extend(region.intersection(band) for region in regions)
        lines.extend(ve._clip(rear, band))
    fill = translate(unary_union(lands), w/2)
    expected = [translate(g, w/2) for g in lines]
    require(material.symmetric_difference(fill).area < .003, "developed section area mismatch")
    require(compare(expected, [LineString(p) for p in paths], tolerance=.002, min_gap=.01)["ok"],
            "retained projection disagrees with developed profile")
    return dict(data=data, bands=bands, centers=flat, edges=expected, fill=fill,
                strokes=[LineString(p) for p in paths], hatch=material, limits=[], hidden=[])


def strokes(geometry):
    merged = line_merge(geometry)
    return [g for g in getattr(merged, "geoms", [merged]) if not g.is_empty and g.length > 1e-5]


def hidden_segments(segments):
    """Union collinear intervals without breaking a dash sequence at a T junction."""
    merged = []
    for points in segments:
        current = LineString(points)
        keep = []
        for other in merged:
            if current.intersection(other).length > 0:
                current = line_merge(current.union(other)).simplify(1e-9)
                require(current.geom_type == "LineString" and len(current.coords) == 2,
                        "ambiguous overlapping projections")
            else:
                keep.append(other)
        merged = keep+[current]
    return [list(g.coords) for g in merged]


def window(size, job):
    w, d, h = size
    require(isinstance(job, dict) and set(job) == {"kind", "depth", "boundary"} and job["kind"] == "local",
            "expected a local window with depth and boundary")
    y = finite(job["depth"])
    require(0 < y < d, "cut depth outside stock")
    vertices = job["boundary"]
    require(isinstance(vertices, (list, tuple)) and 3 <= len(vertices) <= 4097,
            "expected a point list with at most 4096 unique vertices")
    require(all(isinstance(p, (tuple, list)) and len(p) == 2 for p in vertices), "expected [x, z]")
    points = [(finite(x), finite(z)) for x, z in vertices]
    require(all(max(abs(x), abs(z)) <= 1e6 for x, z in points), "boundary outside numerical range")
    if points and points[0] == points[-1]:
        points.pop()
    require(3 <= len(points) <= 4096 and len(set(points)) == len(points), "invalid vertices")
    poly, stock = Polygon(points), box(0, 0, w, h)
    require(poly.is_valid and poly.area > 0, "self-intersecting boundary")
    require(poly.minimum_clearance >= .001, "boundary vertices or edges too close")
    mask = stock.intersection(poly)
    require(mask.geom_type == "Polygon" and 0 < mask.area < stock.area and not mask.interiors,
            "expected one nonempty partial window")
    limits = strokes(mask.boundary.difference(stock.boundary))
    require(limits and all(g.is_simple for g in limits), "invalid local limits")
    require(mask.minimum_clearance >= .001, "degenerate clipped boundary")
    # Simplify before testing direction so dense sampling cannot change the answer.
    simplified = [g.simplify(.04) for g in limits]
    require(any(min(abs(a-c), abs(b-e)) >= .1 for g in simplified
                for (a, b), (c, e) in zip(g.coords, list(g.coords)[1:])),
            "orthogonal window requires a wavy or break-line boundary")
    for g in limits:
        # Permit a short approach to the stock only at genuine open ends.
        if g.is_ring:
            interior = g
        else:
            require(g.length > 2 and all(stock.boundary.distance(Point(p)) < 1e-6
                                        for p in (g.coords[0], g.coords[-1])), "invalid break ends")
            # Allow a slanted entry down to 30 degrees. Only trim the part
            # approaching the inset; never exempt a return to the rim.
            inside = g.intersection(stock.buffer(-.75+1e-8))
            require(not inside.is_empty and inside.length > 0, "break too close to outer edge")
            positions = [g.project(Point(p)) for seg in strokes(inside)
                         for p in (seg.coords[0], seg.coords[-1])]
            require(positions and min(positions) <= 1.5 and max(positions) >= g.length-1.5,
                    "break too close to outer edge")
            interior = substring(g, min(positions), max(positions))
        require(interior.distance(stock.boundary) >= .75-2e-8, "break too close to outer edge")
    return y, mask, limits


def local(body, job):
    x, y, z, w, d, h = sv.bounds(body)
    require((x, y, z) == (0, 0, 0), "place rectangular stock at origin")
    size = [w, d, h]
    depth, mask, limits = window(size, job)
    section = sv.cut_y(body, (0, 0, 0), depth)
    front = sv.view(body, (0, 0, 0), (0, -1, 0))
    top_projection = sv.project(body)
    top = sv.projected_view(top_projection)
    top["hidden"] = hidden_segments(top["hidden"])
    require(not front["circles"] and not section["projection"]["circles"], "linear elevation only")
    stock = box(0, 0, w, h)
    front_lines = unary_union([LineString(p) for p in front["lines"]])
    require(front_lines.equals(stock.boundary), "expected uninterrupted front face")
    raw = unary_union([Polygon(shell, holes) for shell, *holes in section["loops"]])
    outside = stock.difference(mask)
    rim = unary_union(limits)
    cut = unary_union([LineString(p) for p in section["projection"]["lines"]])
    require(raw.covers(rim) and not rim.intersects(cut.difference(stock.boundary)),
            "break line touches air or an internal contour")
    internal = cut.difference(stock.boundary)
    require(internal.is_empty or rim.distance(internal) >= .75, "break too close to feature")
    fill = raw.intersection(mask)
    require(fill.geom_type in ("Polygon", "MultiPolygon") and fill.area > 0, "no hatchable material")
    for part in getattr(fill, "geoms", [fill]):
        core = part.buffer(-.375)
        require(not core.is_empty and core.geom_type == "Polygon"
                and len(core.interiors) == len(part.interiors), "unprintable narrow hatch region or neck")
        # Ignore ordinary corner rounding but reject long unsupported fins
        # that disappear on erosion without disconnecting a component.
        require(core.buffer(.375+1.5).covers(part), "unprintable narrow projecting fin")
    # Draft with boolean clipping. Reconstruct independently using the actual retained half-space.
    thick = strokes(front_lines.difference(mask).union(cut.intersection(mask)))
    hidden_full = unary_union([LineString(p) for p in front["hidden"]])
    require(hidden_full.intersection(rim).length < 1e-5, "coincident hidden line")
    hidden = strokes(hidden_full.difference(mask))
    normal = (0, -1, 0)
    projected = ve.retained_section(body, (0, 0), 1, origin=(0, depth, 0), normal=normal)
    expected = ve._clip(projected, mask) + ve._clip(ve.projection(body, (0, 0), 1, normal=normal), outside)
    require(compare(expected, thick, tolerance=.002, min_gap=.01)["ok"], "local projection mismatch")
    bores = defaultdict(list)
    for c in sv.cylinders(body):
        if c["inside"] and abs(c["axis"][2]) == 1:
            bores[tuple(c["origin"][:2])].append([c["r"], c["bounds"][2]])
    centers = []
    for a, b in sorted({(x, y) for x, y, _ in top["circles"]}):
        levels = sorted(bores[a, b], key=lambda row: row[1], reverse=True)
        require(levels, "cannot determine top bore extent")
        centers.append([a, b, levels])
    # Reconstruct the local section independently from the cut edges, probing material
    # in each cell bounded by the user curve and the real STEP intersection.
    edges = ve.section(body, (0, depth, 0), normal, (0, 2), 1, (0, 0))
    # Align OCC endpoints at the same micron fraction used by cut_y. Check
    # closure before adding the break line, which could hide an open wire.
    wires = unary_union([LineString([(round(a, 6), round(b, 6)) for a, b in e.coords]) for e in edges])
    rings, cuts, dangling, invalid = polygonize_full(wires)
    require(not rings.is_empty and cuts.is_empty and dangling.is_empty and invalid.is_empty,
            "open or invalid STEP section wire")
    cells = sv.polygonize(unary_union([mask.boundary, wires]))
    lands = []
    for cell in cells:
        point = cell.representative_point()
        if mask.contains(point):
            probe = sv.gp_Pnt(point.x, depth, point.y)
            if sv.BRepClass3d_SolidClassifier(body, probe, 1e-7).State() == sv.TopAbs_IN:
                lands.append(cell)
    expected_fill = unary_union(lands)
    require(fill.symmetric_difference(expected_fill).area < .001, "window/STEP material mismatch")
    return dict(data=dict(size=size, top=top), plan_projection=top_projection, centers=centers, limits=limits, hidden=hidden,
                strokes=thick, hatch=fill, edges=expected, fill=expected_fill)


def prepare(body, job):
    require(isinstance(job, dict) and "kind" in job, "section must specify kind")
    return local(body, job) if job["kind"] == "local" else folded(body, job)
