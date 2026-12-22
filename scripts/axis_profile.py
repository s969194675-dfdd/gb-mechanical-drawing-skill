"""Axial cross-section profile reconstruction for full coaxial lathe parts."""

from _common import finite as _num
import math

_TOL = 1e-6
_SPAN_TOL = 1e-5
_TWO_PI = 2.0 * math.pi





def _avg(vals):
    a, b = min(vals), max(vals)
    return a if a == b else sum(vals) / len(vals)


def profile(walls, lo, hi, volume):
    """Reconstruct coaxial lathe profile segments, volume, and area."""
    lo, hi, volume = _num(lo, "lo"), _num(hi, "hi"), _num(volume, "volume")
    if hi - lo <= _TOL or volume <= 0.0:
        raise ValueError("Require lo < hi and positive volume")
    try:
        items = list(walls)
    except TypeError as exc:
        raise ValueError("walls must be iterable") from exc
    if not items:
        raise ValueError("walls cannot be empty")

    groups = []
    for item in items:
        try:
            s_r, e_r, r_r, ins_r, sp_r = item
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("Each wall must be a 5-tuple") from exc
        s, e = _num(s_r, "start"), _num(e_r, "end")
        r, span = _num(r_r, "radius"), _num(sp_r, "angle_span_rad")
        if not isinstance(ins_r, bool):
            raise ValueError("inside_bool must be boolean")
        inside = bool(ins_r)
        if e - s <= _TOL or r <= 0.0 or span <= 0.0 or s < lo - _TOL or e > hi + _TOL:
            raise ValueError("Invalid or out-of-bounds wall")
        cand = [(max(abs(s - _avg(g[0])), abs(e - _avg(g[1])), abs(r - _avg(g[2]))), g)
                for g in groups if g[3] == inside]
        err, best = min(cand, key=lambda x: x[0], default=(_TOL + 1.0, None))
        if err <= _TOL:
            for k, val in enumerate((s, e, r)):
                best[k].append(val)
            best[4] += span
        else:
            groups.append([[s], [e], [r], inside, span])

    merged = []
    for gs, ge, gr, inside, span_sum in groups:
        if abs(span_sum - _TWO_PI) > _SPAN_TOL:
            raise ValueError("Merged wall angle span must equal 2*pi")
        merged.append((_avg(gs), _avg(ge), _avg(gr), inside))

    stations, smap, cluster = [lo], {}, []
    for v in sorted({v for s, e, _, _ in merged for v in (s, e)}):
        if v <= lo + _TOL and v - lo <= hi - v:
            smap[v] = 0
        elif v >= hi - _TOL:
            smap[v] = -1
        else:
            if cluster and v - cluster[0] > _TOL:
                stations.append(_avg(cluster))
                cluster = []
            cluster.append(v)
            smap[v] = len(stations)
    if cluster:
        stations.append(_avg(cluster))
    stations.append(hi)
    hi_idx = len(stations) - 1
    smap = {v: (hi_idx if idx < 0 else idx) for v, idx in smap.items()}
    spans = [(smap[s], smap[e], r, ins) for s, e, r, ins in merged]
    if any(si >= ei for si, ei, _, _ in spans):
        raise ValueError("Degenerate wall span")

    segments = []
    for i in range(hi_idx):
        outers = [r for si, ei, r, ins in spans if not ins and si <= i < ei]
        inners = [r for si, ei, r, ins in spans if ins and si <= i < ei]
        if len(outers) != 1 or len(inners) > 1:
            raise ValueError("Need 1 outer and 0 or 1 inner wall per segment")
        outer_r, inner_r = outers[0], (inners[0] if inners else 0.0)
        if outer_r - inner_r <= _TOL:
            raise ValueError("Nonpositive wall thickness")
        start, end = stations[i], stations[i + 1]
        if segments:
            p = segments[-1]
            if min(p[3], outer_r) - max(p[2], inner_r) <= _TOL:
                raise ValueError("Disconnected neighboring materials")
            if abs(p[2] - inner_r) <= _TOL and abs(p[3] - outer_r) <= _TOL:
                l1, l2 = p[1] - p[0], end - start
                p[2] = p[2] if p[2] == inner_r else (p[2] * l1 + inner_r * l2) / (l1 + l2)
                p[3] = p[3] if p[3] == outer_r else (p[3] * l1 + outer_r * l2) / (l1 + l2)
                p[1] = end
                continue
        segments.append([start, end, inner_r, outer_r])

    computed = sum((math.pi * (o - i) * (o + i) * (e - s) for s, e, i, o in segments), 0.0)
    if not math.isfinite(computed) or abs(computed - volume) > max(0.002, 1e-7 * volume):
        raise ValueError("Reconstructed volume mismatch")
    area = sum((2.0 * (o - i) * (e - s) for s, e, i, o in segments), 0.0)
    return {"segments": segments, "volume": computed, "area": area}
