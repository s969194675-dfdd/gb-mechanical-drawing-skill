"""Search compatible annotation positions on a bounded drawing sheet."""

from _common import finite as _num
import math
from shapely.geometry import LineString, box
from shapely.strtree import STRtree


def _parse_box(raw):
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        raise ValueError("box must have 4 coordinates")
    x0, y0, x1, y1 = (_num(v) for v in raw)
    if not (x0 < x1 and y0 < y1 and math.isfinite(x1 - x0) and math.isfinite(y1 - y0)):
        raise ValueError("degenerate box")
    return (x0, y0, x1, y1)


def _parse_seg(raw):
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        raise ValueError("segment must have 4 coordinates")
    x1, y1, x2, y2 = (_num(v) for v in raw)
    dx, dy = x2 - x1, y2 - y1
    if not (math.isfinite(dx) and math.isfinite(dy) and math.hypot(dx, dy) > 0.0):
        raise ValueError("degenerate segment")
    return LineString(((x1, y1), (x2, y2))), (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))


def _parse_cand(raw):
    if not isinstance(raw, dict) or not set(raw).issubset({"segments", "boxes"}):
        raise ValueError("malformed candidate")
    segs, boxes = raw.get("segments", []), raw.get("boxes", [])
    if not isinstance(segs, (list, tuple)) or not isinstance(boxes, (list, tuple)):
        raise ValueError("segments and boxes must be lists")
    prims = [_parse_seg(s) for s in segs]
    for b in boxes:
        bb = _parse_box(b)
        prims.append((box(*bb), bb))
    if not prims:
        raise ValueError("candidate must contain at least one element")
    xs0, ys0, xs1, ys1 = zip(*(p[1] for p in prims))
    return (min(xs0), min(ys0), max(xs1), max(ys1)), tuple(prims)


def _near(a, b, gap):
    return not (a[2] + gap < b[0] or b[2] + gap < a[0] or a[3] + gap < b[1] or b[3] + gap < a[1])


def solve(groups, frame, obstacles, *, gap=0.8, budget=20000, extension_origins=None):
    gap = _num(gap)
    if gap < 0.0:
        raise ValueError("gap must be nonnegative")
    gap = 0.0 if gap == 0.0 else gap
    if isinstance(budget, bool) or not isinstance(budget, int) or budget < 1:
        raise ValueError("budget must be a positive integer")
    fx0, fy0, fx1, fy1 = _parse_box(frame)
    if not isinstance(obstacles, (list, tuple)):
        raise ValueError("obstacles must be a list")
    obs_geoms = [box(*_parse_box(ob)) for ob in obstacles]
    obs_tree = STRtree(obs_geoms) if obs_geoms else None
    if not isinstance(groups, dict) or not groups:
        raise ValueError("groups must be a nonempty dict")

    thresh = (gap * (1.0 - 1e-12) or gap) if gap > 0.0 else 0.0
    pad = gap * (1.0 + 1e-12) if math.isfinite(gap * (1.0 + 1e-12)) else gap
    hit_geom = (
        (lambda a, b: a.intersects(b)) if gap == 0.0 else (lambda a, b: a.distance(b) < thresh)
    )

    def hits_obs(prims):
        for geom, pb in prims:
            if gap > 0.0:
                q = (pb[0] - pad, pb[1] - pad, pb[2] + pad, pb[3] + pad)
                idxs = (
                    obs_tree.query(box(*q))
                    if all(math.isfinite(v) for v in q)
                    else range(len(obs_geoms))
                )
            else:
                idxs = obs_tree.query(geom)
            if any(hit_geom(geom, obs_geoms[oi]) for oi in idxs):
                return True
        return False

    c_boxes, c_prims, g_boxes, domains = {}, {}, {}, {}
    for gid, cands in groups.items():
        if not isinstance(gid, str) or not gid.strip() or not isinstance(cands, (list, tuple)):
            raise ValueError("invalid group entry")
        parsed = [_parse_cand(c) for c in cands]
        valid, cb_map, cp_map = [], {}, {}
        for idx, (cbox, prims) in enumerate(parsed):
            if (
                cbox[0] < fx0
                or cbox[1] < fy0
                or cbox[2] > fx1
                or cbox[3] > fy1
                or (obs_tree is not None and hits_obs(prims))
            ):
                continue
            valid.append(idx)
            cb_map[idx], cp_map[idx] = cbox, prims
        domains[gid], c_boxes[gid], c_prims[gid] = valid, cb_map, cp_map
        if valid:
            xs0, ys0, xs1, ys1 = zip(*(cb_map[i] for i in valid))
            g_boxes[gid] = (min(xs0), min(ys0), max(xs1), max(ys1))

    def joint(a, b, k1, k2):
        # Only orthogonal extension lines starting at a registered common corner.
        if not extension_origins or a.geom_type != "LineString" or b.geom_type != "LineString":
            return False
        x, y = a.coords[0]
        if (x, y) != b.coords[0] or any(
            (x, y) not in extension_origins.get(k, ()) for k in (k1, k2)
        ):
            return False
        ax, ay = a.coords[-1]
        bx, by = b.coords[-1]
        return (ax == x and by == y) or (ay == y and bx == x)

    pair_cache = {}

    def conflicts(g1, i1, g2, i2):
        if not _near(c_boxes[g1][i1], c_boxes[g2][i2], gap):
            return False
        key = (g1, i1, g2, i2) if g1 < g2 else (g2, i2, g1, i1)
        hit = pair_cache.get(key)
        if hit is None:
            hit = any(
                hit_geom(ga, gb) and not joint(ga, gb, g1, g2)
                for ga, ba in c_prims[g1][i1]
                for gb, bb in c_prims[g2][i2]
                if _near(ba, bb, gap)
            )
            pair_cache[key] = hit
        return hit

    return _search(domains, conflicts, budget, lambda g, idx, u:
                   _near(c_boxes[g][idx], g_boxes[u], gap))


def _search(domains, conflicts, budget, near=None):
    """Deterministic smallest-domain-first search with forward checking."""
    if any(not d for d in domains.values()):
        return {"status": "NO_LAYOUT", "chosen": {}, "explored": 0}
    explored, chosen, cur, stack = 0, {}, domains, []
    while cur:
        g = min(cur, key=lambda k: (len(cur[k]), k))
        stack.append((g, cur[g], 0, cur))
        while stack:
            g, cands, pos, doms = stack[-1]
            if pos >= len(cands):
                stack.pop()
                if stack:
                    del chosen[stack[-1][0]]
                continue
            if explored >= budget:
                return {"status": "LIMIT", "chosen": {}, "explored": explored}
            idx = cands[pos]
            stack[-1] = (g, cands, pos + 1, doms)
            explored += 1
            nxt = {}
            for u, ud in doms.items():
                if u == g:
                    continue
                kept = (
                    ud
                    if near is not None and not near(g, idx, u)
                    else [j for j in ud if not conflicts(g, idx, u, j)]
                )
                if not kept:
                    break
                nxt[u] = kept
            else:
                chosen[g] = idx
                cur = nxt
                break
        else:
            return {"status": "NO_LAYOUT", "chosen": {}, "explored": explored}
    return {"status": "OK", "chosen": {k: chosen[k] for k in domains}, "explored": explored}
