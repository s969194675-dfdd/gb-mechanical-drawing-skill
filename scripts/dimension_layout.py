"""Deterministic outside linear dimension rail planner (paper mm, +X right, +Y up).

Conventions:
- frame: inner paper [xmin, ymin, xmax, ymax]; obstacles: solid NO-GO boxes.
- Horizontal (vertical=False): rail y=r over [ax, bx], loc=[mid_x, r], unrotated
  text [w, h] centered text_gap + h/2 mm above loc.
- Vertical (vertical=True): rail x=r over [ay, by], loc=[r, mid_y], text rotated
  90 deg (box width h, height w) to LEFT of rail with text_gap clearance.
- Extensions start on the measured points (DIMEXO=0) and extend by DIMEXE.
- Valid rails lie outside both points (>= 1 mm beyond) with span >= text_width + 2*arrow.
- Checks: segments/text inside frame; all vs obstacles (gap); diff-dim texts vs
  texts/segments (gap); no collinear overlap; no rail/rail crossing; perp ext OK.
"""
from __future__ import annotations

from _common import finite as _num, read_json as _read_json
import math
from typing import Any, NamedTuple

_EPS = 1e-9
_REQ_KEYS = frozenset({"id", "a", "b", "vertical", "rails", "text_size"})
Box = tuple[float, float, float, float]
Seg = tuple[bool, float, float, float]  # (is_vertical, coord, lo, hi)


class _Cand(NamedTuple):
    rank: int
    loc: list[float]
    tbox: Box
    segs: tuple[Seg, ...]
    sboxes: tuple[Box, ...]
    raw_segs: list[list[float]]




def _seq(v: Any, name: str, length: int | None = None) -> tuple[Any, ...]:
    if not isinstance(v, (list, tuple)) or (length is not None and len(v) != length):
        raise ValueError(f"{name} must be a sequence" + (f" of length {length}" if length else ""))
    return tuple(v)

def _box(v: Any, name: str) -> Box:
    x0, y0, x1, y1 = (_num(c, name) for c in _seq(v, name, 4))
    if x0 >= x1 or y0 >= y1:
        raise ValueError(f"{name} must be a non-reversed box")
    return (x0, y0, x1, y1)

def _in_frame(b: Box, f: Box) -> bool:
    return b[0] >= f[0] - _EPS and b[1] >= f[1] - _EPS and b[2] <= f[2] + _EPS and b[3] <= f[3] + _EPS

def _too_close(a: Box, b: Box, gap: float) -> bool:
    return a[0] < b[2] + gap - _EPS and a[2] > b[0] - gap + _EPS and a[1] < b[3] + gap - _EPS and a[3] > b[1] - gap + _EPS

def _compatible(c1: _Cand, c2: _Cand, gap: float) -> bool:
    if any(_too_close(t, other, gap) for s, q in ((c1,c2),(c2,c1))
           for t in s.sboxes[3:] for other in q.sboxes):
        return False
    if _too_close(c1.tbox, c2.tbox, gap):
        return False
    if any(_too_close(c1.tbox, sb, gap) for sb in c2.sboxes) or any(_too_close(c2.tbox, sb, gap) for sb in c1.sboxes):
        return False
    v1, k1, l1, h1 = c1.segs[0]
    v2, k2, l2, h2 = c2.segs[0]
    if v1 != v2 and l1 - _EPS <= k2 <= h1 + _EPS and l2 - _EPS <= k1 <= h2 + _EPS:
        return False
    for va, ca, la, ha in c1.segs:
        for vb, cb, lb, hb in c2.segs:
            if va == vb and abs(ca - cb) <= _EPS and min(ha, hb) >= max(la, lb) - _EPS:
                return False
    return True

def _build_candidates(req: Any, frame: Box, obstacles: tuple[Box, ...], gap: float,
                      text_gap: float, extension: float, arrow: float) -> tuple[str, list[_Cand]]:
    if not isinstance(req, dict) or set(req.keys()) != _REQ_KEYS:
        raise ValueError("request must be a dict with exact required keys")
    rid = req["id"]
    if not isinstance(rid, str) or not rid.strip():
        raise ValueError("request id must be a nonempty string")
    ax, ay = (_num(c, "a") for c in _seq(req["a"], "a", 2))
    bx, by = (_num(c, "b") for c in _seq(req["b"], "b", 2))
    vert = req["vertical"]
    if not isinstance(vert, bool):
        raise ValueError("vertical must be a bool")
    rails = [_num(r, "rail") for r in _seq(req["rails"], "rails")]
    if not rails:
        raise ValueError("rails must be nonempty")
    tw, th = (_num(c, "text_size") for c in _seq(req["text_size"], "text_size", 2))
    if tw <= 0.0 or th <= 0.0:
        raise ValueError("text_size must be positive")
    if (abs(by - ay) if vert else abs(bx - ax)) + _EPS < tw + 2*arrow:
        return rid, []

    lo_p, hi_p = (min(ax, bx), max(ax, bx)) if vert else (min(ay, by), max(ay, by))
    cands: list[_Cand] = []
    seen_r: set[float] = set()
    for rank, r in enumerate(rails):
        if r in seen_r:
            continue
        seen_r.add(r)
        if hi_p + 1.0 - _EPS > r > lo_p - 1.0 + _EPS:
            continue
        s = 1.0 if r > hi_p else -1.0
        if vert:
            mid, p0, p1 = 0.5 * (ay + by), min(ay, by), max(ay, by)
            loc, tbox = [r, mid], (r - text_gap - th, mid - 0.5 * tw, r - text_gap, mid + 0.5 * tw)
            ea0, ea1, eb0, eb1 = ax, r + extension * s, bx, r + extension * s
            raw = [[r, p0, r, p1], [ea0, ay, ea1, ay], [eb0, by, eb1, by]]
            segs: tuple[Seg, ...] = ((True, r, p0, p1), (False, ay, min(ea0, ea1), max(ea0, ea1)), (False, by, min(eb0, eb1), max(eb0, eb1)))
        else:
            mid, p0, p1 = 0.5 * (ax + bx), min(ax, bx), max(ax, bx)
            loc, tbox = [mid, r], (mid - 0.5 * tw, r + text_gap, mid + 0.5 * tw, r + text_gap + th)
            ea0, ea1, eb0, eb1 = ay, r + extension * s, by, r + extension * s
            raw = [[p0, r, p1, r], [ax, ea0, ax, ea1], [bx, eb0, bx, eb1]]
            segs = ((False, r, p0, p1), (True, ax, min(ea0, ea1), max(ea0, ea1)), (True, bx, min(eb0, eb1), max(eb0, eb1)))
        sboxes = tuple((c, lo, c, hi) if v else (lo, c, hi, c) for v, c, lo, hi in segs)
        # Also reserve the arrowhead width on both sides of each rail.
        radius = arrow / 5
        tips = tuple((x-radius, y-radius, x+radius, y+radius)
                     for x, y in ((raw[0][0], raw[0][1]), (raw[0][2], raw[0][3])))
        sboxes += tips
        boxes = (tbox, *sboxes)
        if all(_in_frame(b, frame) for b in boxes) and not any(_too_close(b, o, gap) for b in boxes for o in obstacles):
            cands.append(_Cand(rank, loc, tbox, segs, sboxes, raw))
    return rid, cands


def plan_dimensions(
    requests: list[dict[str, Any]], frame: list[float], obstacles: list[list[float]], *, gap: float = 0.8, budget: int = 20000,
    text_gap: float = 0.8, extension: float = 2.0, arrow: float = 2.5
) -> dict[str, Any]:
    """Choose collision-free outside linear dimension rails via deterministic MRV search."""
    fbox = _box(frame, "frame")
    obs = tuple(_box(o, "obstacle") for o in _seq(obstacles, "obstacles"))
    g = _num(gap, "gap")
    text_gap, extension, arrow = (_num(v, "dimension style") for v in (text_gap, extension, arrow))
    if min(text_gap, extension, arrow) <= 0:
        raise ValueError("expected positive text_gap, extension and arrow")
    if g < 0.0:
        raise ValueError("gap must be non-negative")
    if isinstance(budget, bool) or not isinstance(budget, int) or budget < 1:
        raise ValueError("budget must be a positive int")
    ids, domains, seen_ids = [], [], set()
    for req in _seq(requests, "requests"):
        rid, cands = _build_candidates(req, fbox, obs, g, text_gap, extension, arrow)
        if rid in seen_ids:
            raise ValueError(f"duplicate request id: {rid!r}")
        seen_ids.add(rid)
        ids.append(rid)
        domains.append(cands)
    n = len(ids)
    if not 1 <= n <= 256:
        raise ValueError("plan 1..256 dimensions per view")
    if any(not d for d in domains):
        return {"status": "NO_LAYOUT", "placements": [], "explored": 0}

    cache: dict[tuple[int, int, int], int] = {}
    chosen, explored, hit_budget = [-1] * n, 0, False

    def _solve(avail: list[int], rem: int) -> bool:
        nonlocal explored, hit_budget
        if rem == 0:
            return True
        var = min((i for i in range(n) if chosen[i] < 0), key=lambda i: (avail[i].bit_count(), i))
        bits = avail[var]
        while bits:
            lsb = bits & -bits
            ci, bits = lsb.bit_length() - 1, bits ^ lsb
            if explored >= budget:
                hit_budget = True
                return False
            explored += 1
            chosen[var] = ci
            nxt, ok = avail.copy(), True
            for j in range(n):
                if chosen[j] < 0:
                    key = (var, ci, j)
                    if key not in cache:
                        cache[key] = sum(1 << cj for cj, c in enumerate(domains[j]) if _compatible(domains[var][ci], c, g))
                    nxt[j] &= cache[key]
                    if nxt[j] == 0:
                        ok = False
                        break
            if ok and _solve(nxt, rem - 1):
                return True
            chosen[var] = -1
            if hit_budget:
                return False
        return False

    if _solve([(1 << len(d)) - 1 for d in domains], n):
        placements = [
            {"id": ids[i], "loc": c.loc, "text_box": list(c.tbox), "segments": c.raw_segs, "rank": c.rank}
            for i in range(n) for c in (domains[i][chosen[i]],)
        ]
        return {"status": "OK", "placements": placements, "explored": explored}
    return {"status": "BUDGET" if hit_budget else "NO_LAYOUT", "placements": [], "explored": explored}

def check_readback(entities, requests, plan, scale_denom):
    """Require native rotated dimensions at planned rails with true endpoints and nominal lengths."""
    if plan["status"] != "OK" or not requests or len(requests) != len(plan["placements"]):
        raise ValueError("expected a completed layout")
    factor = _num(scale_denom, "scale_denom")
    if factor <= 0:
        raise ValueError("invalid dimension scale")
    issues, used = [], set()
    dims = {}
    for ent in entities:
        if ent["kind"] == "DIMENSION":
            tags = dict(ent["tags"])
            dims.setdefault(tags.get(5), []).append(tags)
    for req, p in zip(requests, plan["placements"], strict=True):
        key, handle = req["id"], p.get("handle")
        if key != p["id"] or not handle or handle in used or len(dims.get(handle, ())) != 1:
            issues.append(f"{key}: missing, duplicate or misassigned handle")
            continue
        used.add(handle)
        t = dims[handle][0]
        def point(k):
            return [float(t.get(k, "nan")), float(t.get(k+10, "nan"))]
        axis = int(req["vertical"])
        rail = 1-axis
        if (int(t.get(70, -1)) & 15 or int(t.get(60, 0)) or int(t.get(67, 0))
                or not abs(float(t.get(50, 0))-90*axis) <= 1e-5
                or not abs(point(10)[rail]-p["loc"][rail]) <= 1e-5):
            issues.append(f"{key}: incompatible or displaced rail")
        if not all(math.dist(point(k), req[name]) <= 1e-5 for k, name in ((13,"a"),(14,"b"))):
            issues.append(f"{key}: extension point changed")
        value = abs(req["b"][axis]-req["a"][axis])*factor
        if not abs(float(t.get(42, "nan"))-value) <= 1e-5:
            issues.append(f"{key}: wrong nominal value")
        left, bottom, right, top = p["text_box"]
        x, y = point(11)
        if not (left <= x <= right and bottom <= y <= top):
            issues.append(f"{key}: text anchor outside envelope")
    return issues


if __name__ == "__main__":
    import argparse
    import json
    from pathlib import Path
    cli = argparse.ArgumentParser(description="Plan outside linear dimensions in paper mm")
    cli.add_argument("input", type=Path)
    args = cli.parse_args()
    try:
        result = plan_dimensions(**_read_json(args.input))
    except (OSError, TypeError, ValueError, OverflowError) as exc:
        cli.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    raise SystemExit(int(result["status"] != "OK"))
