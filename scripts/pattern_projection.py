"""Visible model-space outline circles against independent paper-space probes."""
from __future__ import annotations
from _common import finite as _num
import math
from collections import defaultdict
from typing import Any, Callable
import drawing_profile as dp

LAYER, TOL, _CELL = "01_粗实线_轮廓", 1e-4, 2e-4
_KEYS = frozenset({"id", "origin", "scale", "region", "circles"})
_N2 = tuple((dx, dy, 0) for dx in (-1, 0, 1) for dy in (-1, 0, 1))
_N3 = tuple((dx, dy, dz) for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1))



def _seq(v: Any, n: int, name: str) -> tuple[float, ...]:
    if not isinstance(v, (list, tuple)) or len(v) != n:
        raise ValueError(f"{name} must be a sequence of length {n}")
    return tuple(_num(x, name) for x in v)

def _tag_float(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        return None
    try:
        f = float(v.strip()) if isinstance(v, str) else float(v)
    except ValueError:
        return None
    return f if math.isfinite(f) else None

def _fmt(v: float) -> str: return f"{0.0 if abs(v) < 5e-5 else v:.4f}"
def _clean(v: Any) -> str: return repr(v).replace("\n", " ").replace("\r", " ")
def _slim(r: float) -> float: return max(1.0, min(2.0 * r, 5.0))
def _k3(x: float, y: float, z: float, c: float = _CELL, use_z: bool = True) -> tuple[int, int, int]:
    return math.floor(x / c), math.floor(y / c), (math.floor(z / _CELL) if use_z else 0)

def _match(exp: list[tuple[float, float, float]], e_ids: Any, obs: list[tuple[float, float, float]], o_ids: Any, cell: float, use_r: bool, pred: Callable[[float, float, float], bool]) -> tuple[list[tuple[int, int]], set[int], set[int]]:
    grid: dict[tuple[int, int, int], list[int]] = defaultdict(list)
    for oi in o_ids:
        grid[_k3(*obs[oi], cell, use_r)].append(oi)
    cands: list[tuple[float, float, int, int]] = []
    for ei in e_ids:
        ex, ey, er = exp[ei]
        ix, iy, iz = _k3(ex, ey, er, cell, use_r)
        for dx, dy, dz in (_N3 if use_r else _N2):
            for oi in grid.get((ix + dx, iy + dy, iz + dz), ()):
                d, dr = math.hypot(ex - obs[oi][0], ey - obs[oi][1]), abs(er - obs[oi][2])
                if pred(d, dr, er):
                    cands.append((d, dr, ei, oi))
    cands.sort()
    pairs, ue, uo = [], set(), set()
    for _, _, ei, oi in cands:
        if ei not in ue and oi not in uo:
            ue.add(ei)
            uo.add(oi)
            pairs.append((ei, oi))
    return pairs, ue, uo

def _parse_pattern(p: Any) -> tuple[str, tuple[float, float, float, float], list[tuple[float, float, float]]]:
    if not isinstance(p, dict) or set(p) != _KEYS:
        raise ValueError("pattern must be a dict with exact keys id, origin, scale, region, circles")
    pid = p["id"]
    if not isinstance(pid, str) or not pid.strip() or "\n" in pid or "\r" in pid:
        raise ValueError("id must be a nonempty single-line string")
    ox, oy = _seq(p["origin"], 2, "origin")
    scale = _num(p["scale"], "scale")
    x0, y0, x1, y1 = _seq(p["region"], 4, "region")
    raw = p["circles"]
    if scale <= 0.0 or x0 >= x1 or y0 >= y1 or not isinstance(raw, (list, tuple)) or not raw:
        raise ValueError("invalid scale, region, or circles")
    exp: list[tuple[float, float, float]] = []
    seen: dict[tuple[int, int, int], list[tuple[float, float, float]]] = defaultdict(list)
    for item in raw:
        cx, cy, diam = _seq(item, 3, "circle")
        px, py, pd = ox + cx * scale, oy + cy * scale, diam * scale
        pr = pd * 0.5
        if diam <= 0.0 or not (math.isfinite(px) and math.isfinite(py) and math.isfinite(pd) and pr > 0.0):
            raise ValueError("invalid or nonfinite circle")
        if not (x0 <= px <= x1 and y0 <= py <= y1):
            raise ValueError("projected circle center outside region")
        ix, iy, iz = _k3(px, py, pr)
        if any(math.hypot(px - ex, py - ey) <= TOL and abs(pr - ed) <= TOL for dx, dy, dz in _N3 for ex, ey, ed in seen.get((ix + dx, iy + dy, iz + dz), ())):
            raise ValueError("repeated expected circle within tolerance")
        seen[(ix, iy, iz)].append((px, py, pr))
        exp.append((px, py, pr))
    return pid, (x0, y0, x1, y1), exp

def validate_pattern(p: Any) -> None:
    _parse_pattern(p)

def review_pattern(entities: Any, p: Any, *, profile: Any = None, layer_table: dict[str, Any] | None = None) -> dict[str, Any]:
    pid, (x0, y0, x1, y1), exp = _parse_pattern(p)
    if isinstance(entities, (str, bytes, dict)) or not hasattr(entities, "__iter__"):
        raise ValueError("entities must be an iterable of entity dicts")
    ent_list = list(entities)
    prof = dp.bind_profile(profile, None, ent_list)
    obs, findings = [], []
    for ent in ent_list:
        if not isinstance(ent, dict) or not isinstance(ent.get("kind"), str):
            findings.append(f"[{pid}] malformed entity: missing or invalid kind"); continue
        if ent["kind"] != "CIRCLE": continue
        tags = ent.get("tags")
        if not isinstance(tags, (list, tuple)) or any(not isinstance(t, (list, tuple)) or len(t) != 2 or isinstance(t[0], bool) or not isinstance(t[0], int) for t in tags):
            findings.append(f"[{pid}] malformed CIRCLE entity: invalid tags"); continue
        tmap = dict(tags)
        if not prof.entity_has_role(ent, "contour", layer_table=layer_table): continue
        if 67 in tmap:
            s67 = tmap[67].strip() if isinstance(tmap[67], str) else tmap[67]
            if isinstance(s67, bool) or s67 not in (0, 1, "0", "1"):
                findings.append(f"[{pid}] malformed CIRCLE entity at ({_clean(tmap.get(10))}, {_clean(tmap.get(20))}): invalid space tag 67"); continue
            if s67 in (1, "1"): continue
        x, y, r = _tag_float(tmap.get(10)), _tag_float(tmap.get(20)), _tag_float(tmap.get(40))
        if x is not None and y is not None and not (x0 <= x <= x1 and y0 <= y <= y1): continue
        if not (layer_table or {}).get(tmap.get(8, "0"), {}).get("printable", True):
            findings.append(f"[{pid}] nonprinting contour layer")
            continue
        if x is None or y is None or r is None or r <= 0.0:
            findings.append(f"[{pid}] malformed CIRCLE entity at ({_clean(tmap.get(10))}, {_clean(tmap.get(20))}) r={_clean(tmap.get(40))}"); continue
        if (_tag_float(tmap.get(60, 0)) != 0 or _tag_float(tmap.get(210, 0)) != 0
                or _tag_float(tmap.get(220, 0)) != 0 or _tag_float(tmap.get(230, 1)) != 1
                or str(tmap.get(6, "BYLAYER")).upper() not in ("BYLAYER", "CONTINUOUS")):
            findings.append(f"[{pid}] hidden or unsupported circle at ({x}, {y})")
            continue
        obs.append((x, y, r))
    obs.sort()
    exact, me, mo = _match(exp, range(len(exp)), obs, range(len(obs)), _CELL, True, lambda d, dr, _: d <= TOL and dr <= TOL)
    seen: dict[tuple[int, int, int], list[tuple[float, float, float]]] = defaultdict(list)
    for oi in mo: seen[_k3(*obs[oi])].append(obs[oi])
    rem_o: list[int] = []
    for oi, (ox, oy, or_) in enumerate(obs):
        if oi in mo: continue
        ix, iy, iz = _k3(ox, oy, or_)
        if any(math.hypot(ox - sx, oy - sy) <= TOL and abs(or_ - sr) <= TOL for dx, dy, dz in _N3 for sx, sy, sr in seen.get((ix + dx, iy + dy, iz + dz), ())):
            findings.append(f"[{pid}] duplicate circle at ({_fmt(ox)}, {_fmt(oy)}) r={_fmt(or_)}")
        else:
            seen[(ix, iy, iz)].append((ox, oy, or_))
            rem_o.append(oi)
    rem_e = [ei for ei in range(len(exp)) if ei not in me]
    rpairs, re_, ro_ = _match(exp, rem_e, obs, rem_o, _CELL, False, lambda d, dr, _: d <= TOL)
    findings.extend(f"[{pid}] incorrect radius at ({_fmt(obs[oi][0])}, {_fmt(obs[oi][1])}): observed r={_fmt(obs[oi][2])}, expected r={_fmt(exp[ei][2])}" for ei, oi in rpairs)
    rem_e, rem_o = [ei for ei in rem_e if ei not in re_], [oi for oi in rem_o if oi not in ro_]
    se, so = set(), set()
    if rem_e and rem_o:
        spairs, se, so = _match(exp, rem_e, obs, rem_o, max(_slim(exp[ei][2]) for ei in rem_e) + 1e-3, True, lambda d, dr, er: dr <= TOL and d <= _slim(er))
        findings.extend(f"[{pid}] shifted circle: expected ({_fmt(exp[ei][0])}, {_fmt(exp[ei][1])}), observed ({_fmt(obs[oi][0])}, {_fmt(obs[oi][1])}) r={_fmt(obs[oi][2])}" for ei, oi in spairs)
    findings.extend(f"[{pid}] missing circle at ({_fmt(exp[ei][0])}, {_fmt(exp[ei][1])}) r={_fmt(exp[ei][2])}" for ei in rem_e if ei not in se)
    findings.extend(f"[{pid}] extra circle at ({_fmt(obs[oi][0])}, {_fmt(obs[oi][1])}) r={_fmt(obs[oi][2])}" for oi in rem_o if oi not in so)
    findings.sort()
    coverage = dp.probe_coverage(prof, findings, ent_list, ("contour",), layer_table)
    return {**coverage, "id": pid, "expected": len(exp), "matched": len(exact), "observed": len(obs), "findings": findings}


if __name__ == "__main__":
    import sheet_normalize as sn
    try:
        import argparse
        import json
        from pathlib import Path
        from _common import read_json as _read_json

        ap = argparse.ArgumentParser(description=__doc__)
        ap.add_argument("dxf", type=Path)
        ap.add_argument("pattern_json", type=Path)
        dp.add_profile_args(ap)
        args = ap.parse_args()
        prof_arg = dp.profile_from_args(args)
        norm_dxf = sn.prepare_dxf(args.dxf, layout_name=args.layout_name)
        prof = dp.bind_profile(prof_arg, norm_dxf.tables, norm_dxf.entities)
        res = review_pattern(norm_dxf.entities, _read_json(args.pattern_json), profile=prof, layer_table=dp.parse_layer_table(norm_dxf.tables))
        print(json.dumps(res, ensure_ascii=False, indent=2))
        raise SystemExit(int(bool(res["findings"])))
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, IndexError, ArithmeticError) as exc:
        print(json.dumps({"status": "UNVERIFIED", "reason": str(exc)}, ensure_ascii=False))
        raise SystemExit(2)
