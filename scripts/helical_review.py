"""Probe real X-axis threaded through-bores before using a conventional drawing."""
import math
from statistics import median

from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
from OCP.gp import gp_Lin

from _common import read_json, require, sha
from thread_evidence import basic_bore, validate
from standard_forms import volume, sheet, emit, audit
import step_views as sv


def _inner_radius(ray, outer):
    """Validate both walls and collapse coincident seam hits, independent of hit order."""
    require(ray.IsDone() and ray.NbPnt() >= 2, "ray missing wall intersections")
    radii = sorted(ray.WParameter(k+1) for k in range(ray.NbPnt()))
    require(all(math.isfinite(r) and r > 0 for r in radii), "invalid radial distance")
    require(abs(radii[-1] - outer) < .001, "missing outer wall")
    inside = [r for r in radii if outer - r > .001]
    require(inside and inside[-1] - inside[0] < .001, "unexpected radial topology")
    return inside[0]


def probe(body, major, pitch, traces=None):
    """Measure actual radii on angularly separated axial lines, allowing arbitrary phase."""
    basic_bore(major, pitch)
    start, y, z, length, outer, top = sv.bounds(body)
    require(start == 0 and top == outer == -y == -z and 20 <= length <= 42
            and 12 <= outer <= 19, "expected coaxial sleeve at X=0")
    ray = IntCurvesFace_ShapeIntersector()
    ray.Load(body, 1e-6)
    all_rows, phases, periods, angles = [], [], [], []
    for j in range(4):
        theta = .193 + math.tau*j/4
        direction = sv.gp_Dir(0, math.cos(theta), math.sin(theta))
        rows = []
        count = math.ceil(24*length/pitch)
        for i in range(count):
            x = (i+.37)*length/count
            ray.Perform(gp_Lin(sv.gp_Pnt(x, 0, 0), direction), 0, outer+1)
            rows.append((x, _inner_radius(ray, outer)))
        low, high = min(r for x,r in rows), max(r for x,r in rows)
        require(high-low > .4 and abs(high-major/2)<.002, "no matching thread depth")
        mid = (low+high)/2
        rising = []
        for (x,r), (X,R) in zip(rows, rows[1:]):
            if r <= mid < R:
                rising.append(x+(X-x)*(mid-r)/(R-r))
            if min(r,R) > low+.01 and max(r,R) < high-.01 and abs(r-R)>.001:
                angles.append(2*math.degrees(math.atan((X-x)/abs(R-r))))
        require(len(rising) >= 6, "too few turns")
        periods.extend(b-a for a,b in zip(rising, rising[1:]))
        phases.append(rising[0])
        all_rows.append(rows)
    measured = median(periods)
    require(max(abs(d-pitch) for d in periods) < .002, "pitch or periodicity mismatch")
    shifts = [math.remainder(b-a, measured) for a,b in zip(phases, phases[1:]+phases[:1])]
    require(all(abs(d-measured/4)<.002 for d in shifts), "not a right-handed single start")
    require(angles and max(abs(a-60) for a in angles)<.3, "flank angle mismatch")
    # Mid-height on the ascending flank is 7P/32 before the centre of the root flat.
    peak = phases[0]+pitch*7/32
    hi = major/2
    lo = hi - 5*math.sqrt(3)*pitch/16
    error = 0
    for j, rows in enumerate(all_rows):
        for x, radius in rows:
            d = abs(math.remainder(x-peak-j*pitch/4, pitch))
            predicted = min(hi, max(lo, hi-math.sqrt(3)*(d-pitch/16)))
            error = max(error, abs(radius-predicted))
    # A fifth non-quarter turn rejects multi-start profiles aliased by four cardinal rays.
    angle = .193 + math.tau*math.sqrt(2)/10
    direction = sv.gp_Dir(0, math.cos(angle), math.sin(angle))
    for x, _ in all_rows[0][::7]:
        ray.Perform(gp_Lin(sv.gp_Pnt(x, 0, 0), direction), 0, outer+1)
        d = abs(math.remainder(x-peak-pitch*math.sqrt(2)/10, pitch))
        predicted = min(hi, max(lo, hi-math.sqrt(3)*(d-pitch/16)))
        require(abs(_inner_radius(ray, outer)-predicted) < .002, "auxiliary phase mismatch")
    require(error < .002, "profile residual")
    # Integrate the flats and both linear flanks over one angular period.
    mean_sq = lo**2/4 + hi**2/8 + 5*(lo**2+lo*hi+hi**2)/24
    delta = abs(volume(body)-math.pi*length*(outer**2-mean_sq))
    require(delta < .01, "unexplained geometry outside sampled rays")
    if traces is not None:
        traces.extend(all_rows)
    return dict(length=length, outer=outer, major=round(2*high, 6), minor=round(2*low, 6),
                pitch=round(measured, 6), hand="RH", starts=1, flank_deg=round(median(angles), 5),
                samples=sum(map(len, all_rows)), quarter_shifts=[round(d, 6) for d in shifts],
                max_error_mm=round(error, 8), delta_mm3=round(delta, 7))


def analyze(path):
    card = path.with_suffix(".json")
    data = read_json(card)
    require(set(data)=={"step","thread","hand","starts"} and data["step"]==sha(path)
            and data["hand"]=="RH" and type(data["starts"]) is int and data["starts"]==1,
            "unbound design or unsupported hand/starts")
    spec = data["thread"]
    metrics = probe(sv.shape(path), spec["major"], spec["pitch"])
    measured = dict(surface="bore", start=0, end=metrics["length"], diameter=round(metrics["minor"],3))
    label = validate(spec, measured)
    result = dict(length=metrics["length"], R=metrics["outer"], r=measured["diameter"]/2,
                  thread=spec, measured=measured, label=label, helix=metrics, evidence=sha(card))
    sheet(result)
    return result
