"""Whole-line CSG ray-solid material interval evaluator (stdlib Python 3.11+).

Computes sorted, merged ``[lo, hi]`` material intervals along the full line
``p(t) = origin + t * direction`` (signed ``t``, unnormalized ``direction``)
for CSG trees of strict boxes, arbitrary-axis flat-capped cylinders, spheres,
and boolean ``union`` / ``difference`` / ``intersection`` nodes.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Callable

__all__ = [
    "EPS",
    "AmbiguousCut",
    "validate_solid",
    "compile_solid",
    "ray_intervals",
]

EPS: float = 1e-8
_DIR_ZERO: float = 1e-15

_Vec3 = tuple[float, float, float]
_Interval = tuple[float, float]
_EvalResult = tuple[list[_Interval], list[_Interval]]  # (solid, ambiguous)

_BOX_KEYS = frozenset({"kind", "lo", "hi"})
_CYL_KEYS = frozenset({"kind", "a", "b", "radius"})
_SPH_KEYS = frozenset({"kind", "center", "radius"})
_BOOL_KEYS = frozenset({"kind", "left", "right"})
_BOOL_KINDS = frozenset({"union", "difference", "intersection"})


class AmbiguousCut(ValueError):
    """Raised when a ray is coplanar with or tangent to an exposed solid boundary."""


@dataclass(frozen=True, slots=True)
class _Box:
    lo: _Vec3
    hi: _Vec3
    mid: _Vec3
    tol: _Vec3


@dataclass(frozen=True, slots=True)
class _Sphere:
    center: _Vec3
    radius: float
    tol: float


@dataclass(frozen=True, slots=True)
class _Cylinder:
    mid: _Vec3
    axis: _Vec3
    half_len: float
    radius: float
    tol_r: float
    tol_z: float


@dataclass(frozen=True, slots=True)
class _BoolOp:
    kind: str
    left: _CompiledNode
    right: _CompiledNode


_CompiledNode = _Box | _Sphere | _Cylinder | _BoolOp


def _as_finite_float(val: Any, name: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"{name} must be a finite real number")
    try:
        out = float(val)
    except OverflowError as exc:
        raise ValueError(f"{name} overflows float") from exc
    if not math.isfinite(out):
        raise ValueError(f"{name} must be finite")
    return out


def _as_vec3(val: Any, name: str) -> _Vec3:
    if not isinstance(val, (list, tuple)) or len(val) != 3:
        raise ValueError(f"{name} must be a 3-element list or tuple")
    return (
        _as_finite_float(val[0], f"{name}[0]"),
        _as_finite_float(val[1], f"{name}[1]"),
        _as_finite_float(val[2], f"{name}[2]"),
    )


def _dot(a: _Vec3, b: _Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _compile_node(node: Any, active: set[int]) -> _CompiledNode:
    if not isinstance(node, dict):
        raise ValueError("solid node must be a dict")
    nid = id(node)
    if nid in active:
        raise ValueError("cyclic solid tree")
    kind = node.get("kind")
    if not isinstance(kind, str):
        raise ValueError("node 'kind' must be a string")

    keys = frozenset(node.keys())
    if kind == "box":
        if keys != _BOX_KEYS:
            raise ValueError("box node must have exact keys {'kind', 'lo', 'hi'}")
        lo = _as_vec3(node["lo"], "lo")
        hi = _as_vec3(node["hi"], "hi")
        spans = (hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2])
        if any(not (lo[i] < hi[i]) or not math.isfinite(spans[i]) or spans[i] <= 0.0 for i in range(3)):
            raise ValueError("box must satisfy strict lo < hi on every axis")
        mid = (lo[0] + 0.5 * spans[0], lo[1] + 0.5 * spans[1], lo[2] + 0.5 * spans[2])
        if not all(math.isfinite(c) for c in mid):
            raise ValueError("box midpoint is not finite")
        tol = (min(EPS, 0.25 * spans[0]), min(EPS, 0.25 * spans[1]), min(EPS, 0.25 * spans[2]))
        return _Box(lo=lo, hi=hi, mid=mid, tol=tol)

    if kind == "sphere":
        if keys != _SPH_KEYS:
            raise ValueError("sphere node must have exact keys {'kind', 'center', 'radius'}")
        center = _as_vec3(node["center"], "center")
        radius = _as_finite_float(node["radius"], "radius")
        if radius <= 0.0:
            raise ValueError("sphere radius must be positive")
        return _Sphere(center=center, radius=radius, tol=min(EPS, 0.25 * radius))

    if kind == "cylinder":
        if keys != _CYL_KEYS:
            raise ValueError("cylinder node must have exact keys {'kind', 'a', 'b', 'radius'}")
        a = _as_vec3(node["a"], "a")
        b = _as_vec3(node["b"], "b")
        radius = _as_finite_float(node["radius"], "radius")
        if radius <= 0.0:
            raise ValueError("cylinder radius must be positive")
        dx, dy, dz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        if not (math.isfinite(dx) and math.isfinite(dy) and math.isfinite(dz)):
            raise ValueError("cylinder axis vector is not finite")
        length = math.hypot(dx, dy, dz)
        if not math.isfinite(length) or length <= 0.0:
            raise ValueError("cylinder axis must be nonzero")
        axis = (dx / length, dy / length, dz / length)
        mid = (a[0] + 0.5 * dx, a[1] + 0.5 * dy, a[2] + 0.5 * dz)
        if not all(math.isfinite(c) for c in mid):
            raise ValueError("cylinder midpoint is not finite")
        return _Cylinder(
            mid=mid,
            axis=axis,
            half_len=0.5 * length,
            radius=radius,
            tol_r=min(EPS, 0.25 * radius),
            tol_z=min(EPS, 0.25 * length),
        )

    if kind in _BOOL_KINDS:
        if keys != _BOOL_KEYS:
            raise ValueError(f"{kind} node must have exact keys {{'kind', 'left', 'right'}}")
        active.add(nid)
        try:
            left = _compile_node(node["left"], active)
            right = _compile_node(node["right"], active)
        finally:
            active.remove(nid)
        return _BoolOp(kind=kind, left=left, right=right)

    raise ValueError(f"unsupported solid kind: {kind!r}")


def _merge_intervals(items: list[_Interval], drop_thin: bool) -> list[_Interval]:
    if not items:
        return []
    ordered = sorted(items)
    merged: list[_Interval] = []
    cur_lo, cur_hi = ordered[0]
    for lo, hi in ordered[1:]:
        if lo <= cur_hi + EPS:
            if hi > cur_hi:
                cur_hi = hi
        else:
            if not drop_thin or cur_hi - cur_lo > EPS:
                merged.append((cur_lo, cur_hi))
            cur_lo, cur_hi = lo, hi
    if not drop_thin or cur_hi - cur_lo > EPS:
        merged.append((cur_lo, cur_hi))
    return merged


def _intersect_solid(a: list[_Interval], b: list[_Interval]) -> list[_Interval]:
    out: list[_Interval] = []
    i = j = 0
    while i < len(a) and j < len(b):
        lo = a[i][0] if a[i][0] > b[j][0] else b[j][0]
        hi = a[i][1] if a[i][1] < b[j][1] else b[j][1]
        if hi - lo > EPS:
            out.append((lo, hi))
        if a[i][1] < b[j][1]:
            i += 1
        else:
            j += 1
    return _merge_intervals(out, drop_thin=True)


def _subtract_raw(a: list[_Interval], b: list[_Interval], min_len: float) -> list[_Interval]:
    if not a or not b:
        return list(a)
    out: list[_Interval] = []
    j = 0
    nb = len(b)
    for a0, a1 in a:
        while j < nb and b[j][1] <= a0:
            j += 1
        cur = a0
        k = j
        while k < nb and b[k][0] < a1:
            b0, b1 = b[k]
            if b0 - cur > min_len:
                out.append((cur, b0))
            if b1 > cur:
                cur = b1
                if cur >= a1:
                    break
            k += 1
        if a1 - cur > min_len:
            out.append((cur, a1))
    return out


def _subtract_amb(
    amb: list[_Interval],
    cover_solid: list[_Interval],
    cover_amb: list[_Interval],
) -> list[_Interval]:
    if not amb or not cover_solid:
        return list(amb)
    if cover_amb:
        tainted = _merge_intervals([(c0 - EPS, c1 + EPS) for c0, c1 in cover_amb], drop_thin=False)
        pure_cover = _subtract_raw(cover_solid, tainted, min_len=0.0)
    else:
        pure_cover = cover_solid
    if not pure_cover:
        return list(amb)

    out: list[_Interval] = []
    for a0, a1 in amb:
        if a1 - a0 <= EPS:
            p = 0.5 * (a0 + a1)
            if not any(c0 + EPS < p < c1 - EPS for c0, c1 in pure_cover):
                out.append((a0, a1))
        else:
            out.extend(_subtract_raw([(a0, a1)], pure_cover, min_len=EPS))
    return _merge_intervals(out, drop_thin=False)


def _intersect_amb(
    amb: list[_Interval],
    mask_solid: list[_Interval],
    mask_amb: list[_Interval],
) -> list[_Interval]:
    if not amb:
        return []
    mask = _merge_intervals(mask_solid + mask_amb, drop_thin=False)
    if not mask:
        return []
    out: list[_Interval] = []
    for a0, a1 in amb:
        if a1 - a0 <= EPS:
            p = 0.5 * (a0 + a1)
            if any(m0 - EPS <= p <= m1 + EPS for m0, m1 in mask):
                out.append((a0, a1))
        else:
            for m0, m1 in mask:
                if m1 - m0 <= EPS:
                    p = 0.5 * (m0 + m1)
                    if a0 - EPS <= p <= a1 + EPS:
                        out.append((p, p))
                else:
                    lo = a0 if a0 > m0 else m0
                    hi = a1 if a1 < m1 else m1
                    if hi - lo > EPS:
                        out.append((lo, hi))
    return _merge_intervals(out, drop_thin=False)


def _shift_origin(o: _Vec3, u: _Vec3, ref: _Vec3) -> tuple[float, _Vec3]:
    """Shift ray origin to closest point to ``ref`` to prevent distant-origin cancellation."""
    wx, wy, wz = o[0] - ref[0], o[1] - ref[1], o[2] - ref[2]
    s_ref = -(wx * u[0] + wy * u[1] + wz * u[2])
    qx = wx + s_ref * u[0]
    qy = wy + s_ref * u[1]
    qz = wz + s_ref * u[2]
    ds = -(qx * u[0] + qy * u[1] + qz * u[2])
    s_ref += ds
    return s_ref, (qx + ds * u[0], qy + ds * u[1], qz + ds * u[2])


def _eval_sphere(node: _Sphere, o: _Vec3, u: _Vec3) -> _EvalResult:
    s_ref, q = _shift_origin(o, u, node.center)
    d_perp = math.hypot(q[0], q[1], q[2])
    margin = node.radius - d_perp
    if margin < -node.tol:
        return [], []
    if margin <= node.tol:
        return [], [(s_ref, s_ref)]
    half = math.sqrt(margin * (node.radius + d_perp))
    return [(s_ref - half, s_ref + half)], []


def _eval_box(node: _Box, o: _Vec3, u: _Vec3) -> _EvalResult:
    s_ref, _ = _shift_origin(o, u, node.mid)
    neg_inf = -math.inf
    pos_inf = math.inf
    e_lo = i_lo = o_lo = neg_inf
    e_hi = i_hi = o_hi = pos_inf
    inner_ok = True
    exact_ok = True
    axis_exact: list[_Interval] = []

    for k in range(3):
        lo_rel = (node.lo[k] - o[k]) - s_ref * u[k]
        hi_rel = (node.hi[k] - o[k]) - s_ref * u[k]
        tol = node.tol[k]
        uk = u[k]
        if abs(uk) <= _DIR_ZERO:
            if lo_rel - tol > 0.0 or hi_rel + tol < 0.0:
                return [], []
            if lo_rel + tol >= 0.0 or hi_rel - tol <= 0.0:
                inner_ok = False
            if lo_rel > 0.0 or hi_rel < 0.0:
                exact_ok = False
            continue

        inv = 1.0 / uk
        if uk > 0.0:
            ae0, ae1 = lo_rel * inv, hi_rel * inv
            ai0, ai1 = (lo_rel + tol) * inv, (hi_rel - tol) * inv
            ao0, ao1 = (lo_rel - tol) * inv, (hi_rel + tol) * inv
        else:
            ae0, ae1 = hi_rel * inv, lo_rel * inv
            ai0, ai1 = (hi_rel - tol) * inv, (lo_rel + tol) * inv
            ao0, ao1 = (hi_rel + tol) * inv, (lo_rel - tol) * inv

        axis_exact.append((ae0, ae1))
        if ae0 > e_lo:
            e_lo = ae0
        if ae1 < e_hi:
            e_hi = ae1
        if ai0 > i_lo:
            i_lo = ai0
        if ai1 < i_hi:
            i_hi = ai1
        if ao0 > o_lo:
            o_lo = ao0
        if ao1 < o_hi:
            o_hi = ao1

    if o_lo > o_hi:
        return [], []
    if inner_ok and i_lo < i_hi:
        return [(s_ref + e_lo, s_ref + e_hi)], []

    if exact_ok and e_lo <= e_hi:
        if e_hi - e_lo <= EPS:
            m = s_ref + 0.5 * (e_lo + e_hi)
            return [], [(m, m)]
        return [], [(s_ref + e_lo, s_ref + e_hi)]

    if o_hi - o_lo <= 4.0 * EPS:
        m = s_ref + 0.5 * (o_lo + o_hi)
        return [], [(m, m)]

    lo, hi = o_lo, o_hi
    for ae0, ae1 in axis_exact:
        if ae0 <= hi and ae1 >= lo:
            if ae0 > lo:
                lo = ae0
            if ae1 < hi:
                hi = ae1
    if hi - lo <= EPS:
        m = s_ref + 0.5 * (lo + hi)
        return [], [(m, m)]
    return [], [(s_ref + lo, s_ref + hi)]


def _cyl_radial_slab(
    q_rad_len: float,
    d_perp: float,
    b_coef: float,
    u_rad_len: float,
    radius: float,
) -> _Interval | None:
    if u_rad_len <= _DIR_ZERO:
        return (-math.inf, math.inf) if q_rad_len <= radius else None
    margin = radius - d_perp
    if margin < 0.0:
        return None
    a_coef = u_rad_len * u_rad_len
    c_coef = (q_rad_len - radius) * (q_rad_len + radius)
    disc_sqrt = u_rad_len * math.sqrt(margin * (radius + d_perp))
    if b_coef >= 0.0:
        q_val = -(b_coef + disc_sqrt)
    else:
        q_val = -(b_coef - disc_sqrt)
    if q_val == 0.0:
        return (0.0, 0.0)
    r1 = q_val / a_coef
    r2 = c_coef / q_val
    return (r1, r2) if r1 <= r2 else (r2, r1)


def _cyl_axial_slab(q_ax: float, u_ax: float, half_len: float) -> _Interval | None:
    if abs(u_ax) <= _DIR_ZERO:
        return (-math.inf, math.inf) if abs(q_ax) <= half_len else None
    t1 = (-half_len - q_ax) / u_ax
    t2 = (half_len - q_ax) / u_ax
    return (t1, t2) if t1 <= t2 else (t2, t1)


def _pair_intersect(a: _Interval | None, b: _Interval | None) -> _Interval | None:
    if a is None or b is None:
        return None
    lo = a[0] if a[0] > b[0] else b[0]
    hi = a[1] if a[1] < b[1] else b[1]
    return (lo, hi) if lo <= hi else None


def _eval_cylinder(node: _Cylinder, o: _Vec3, u: _Vec3) -> _EvalResult:
    s_ref, q = _shift_origin(o, u, node.mid)
    v = node.axis
    u_ax = _dot(u, v)
    q_ax = _dot(q, v)
    u_rad = (u[0] - u_ax * v[0], u[1] - u_ax * v[1], u[2] - u_ax * v[2])
    q_rad = (q[0] - q_ax * v[0], q[1] - q_ax * v[1], q[2] - q_ax * v[2])

    u_rad_len = math.hypot(u_rad[0], u_rad[1], u_rad[2])
    q_rad_len = math.hypot(q_rad[0], q_rad[1], q_rad[2])
    b_coef = _dot(q_rad, u_rad)

    if u_rad_len > _DIR_ZERO:
        e_rad = (u_rad[0] / u_rad_len, u_rad[1] / u_rad_len, u_rad[2] / u_rad_len)
        proj = -_dot(q_rad, e_rad)
        ds_rad_center = proj / u_rad_len
        q_perp = (q_rad[0] + proj * e_rad[0], q_rad[1] + proj * e_rad[1], q_rad[2] + proj * e_rad[2])
        d_perp = math.hypot(q_perp[0], q_perp[1], q_perp[2])
    else:
        ds_rad_center = 0.0
        d_perp = q_rad_len

    out_rad = _cyl_radial_slab(q_rad_len, d_perp, b_coef, u_rad_len, node.radius + node.tol_r)
    out_ax = _cyl_axial_slab(q_ax, u_ax, node.half_len + node.tol_z)
    outer = _pair_intersect(out_rad, out_ax)
    if outer is None:
        return [], []

    in_rad = _cyl_radial_slab(q_rad_len, d_perp, b_coef, u_rad_len, node.radius - node.tol_r)
    in_ax = _cyl_axial_slab(q_ax, u_ax, node.half_len - node.tol_z)
    inner = _pair_intersect(in_rad, in_ax)

    ex_rad = _cyl_radial_slab(q_rad_len, d_perp, b_coef, u_rad_len, node.radius)
    ex_ax = _cyl_axial_slab(q_ax, u_ax, node.half_len)
    exact = _pair_intersect(ex_rad, ex_ax)

    if inner is not None and inner[0] < inner[1]:
        assert exact is not None
        return [(s_ref + exact[0], s_ref + exact[1])], []

    # Ambiguous boundary / coplanar / tangent touch inside outer constraints.
    if u_rad_len > 1e-12 and d_perp >= node.radius - node.tol_r:
        p = min(max(ds_rad_center, outer[0]), outer[1])
        return [], [(s_ref + p, s_ref + p)]

    if exact is not None:
        if exact[1] - exact[0] <= EPS:
            m = s_ref + 0.5 * (exact[0] + exact[1])
            return [], [(m, m)]
        return [], [(s_ref + exact[0], s_ref + exact[1])]

    if outer[1] - outer[0] <= 4.0 * EPS:
        m = s_ref + 0.5 * (outer[0] + outer[1])
        return [], [(m, m)]

    lo, hi = outer
    for slab in (ex_rad, ex_ax):
        if slab is not None and slab[0] <= hi and slab[1] >= lo:
            if slab[0] > lo:
                lo = slab[0]
            if slab[1] < hi:
                hi = slab[1]
    if hi - lo <= EPS:
        m = s_ref + 0.5 * (lo + hi)
        return [], [(m, m)]
    return [], [(s_ref + lo, s_ref + hi)]


def _eval_node(node: _CompiledNode, o: _Vec3, u: _Vec3) -> _EvalResult:
    if isinstance(node, _Box):
        return _eval_box(node, o, u)
    if isinstance(node, _Sphere):
        return _eval_sphere(node, o, u)
    if isinstance(node, _Cylinder):
        return _eval_cylinder(node, o, u)

    l_solid, l_amb = _eval_node(node.left, o, u)
    r_solid, r_amb = _eval_node(node.right, o, u)

    if node.kind == "union":
        solid = _merge_intervals(l_solid + r_solid, drop_thin=True)
        amb = _merge_intervals(
            _subtract_amb(l_amb, r_solid, r_amb) + _subtract_amb(r_amb, l_solid, l_amb),
            drop_thin=False,
        )
        return solid, amb

    if node.kind == "intersection":
        solid = _intersect_solid(l_solid, r_solid)
        amb = _merge_intervals(
            _intersect_amb(l_amb, r_solid, r_amb) + _intersect_amb(r_amb, l_solid, l_amb),
            drop_thin=False,
        )
        return solid, amb

    # difference: left \ right
    r_amb_segs = [iv for iv in r_amb if iv[1] - iv[0] > EPS]
    cut_mask = _merge_intervals(r_solid + r_amb_segs, drop_thin=True)
    solid = _subtract_raw(l_solid, cut_mask, min_len=EPS)
    amb = _merge_intervals(
        _subtract_amb(l_amb, r_solid, r_amb) + _intersect_amb(r_amb, l_solid, l_amb),
        drop_thin=False,
    )
    return solid, amb


def validate_solid(node: Any) -> None:
    """Public API. Validate a CSG solid dictionary tree; raises ``ValueError`` if invalid."""
    _compile_node(node, set())


def compile_solid(node: Any) -> Callable[[Any, Any], list[list[float]]]:
    """Validate ``node`` once and return a reusable ``(origin, direction) -> list`` probe."""
    compiled = _compile_node(node, set())

    def probe(origin: Any, direction: Any) -> list[list[float]]:
        o = _as_vec3(origin, "origin")
        d = _as_vec3(direction, "direction")
        d_len = math.hypot(d[0], d[1], d[2])
        if not math.isfinite(d_len) or d_len <= 0.0:
            raise ValueError("direction must be nonzero")
        u = (d[0] / d_len, d[1] / d_len, d[2] / d_len)
        solid, amb = _eval_node(compiled, o, u)
        if amb:
            raise AmbiguousCut("ray is coplanar with or tangent to solid boundary")
        merged = _merge_intervals(solid, drop_thin=True)
        inv = 1.0 / d_len
        values = [[lo * inv, hi * inv] for lo, hi in merged]
        if not math.isfinite(inv) or any(not math.isfinite(t) for iv in values for t in iv):
            raise ValueError("ray parametrization is outside floating-point range")
        return values

    return probe


def ray_intervals(node: Any, origin: Any, direction: Any) -> list[list[float]]:
    """Public API. Return sorted ``[lo, hi]`` material intervals on ``p(t) = origin + t * direction``."""
    return compile_solid(node)(origin, direction)
