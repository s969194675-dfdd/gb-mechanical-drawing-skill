"""Axial cross-section intervals for Z-parallel cylindrical solids.

Assumptions and scope:
- Single solid (body == 0) bounded solely by full 360-deg Z-parallel circular
  cylindrical faces and horizontal (Z-constant) planar faces.
- General B-Reps (tilted axes, partial arcs, multi-body) are rejected rather
  than guessed. Because inputs carry only axis/radius/AABB (no angular trims),
  completeness is checked by matching XY AABB to center +/- radius within eps;
  a partial arc spanning all four cardinal extrema is indistinguishable.
- origin_mm[2] is only a point on the infinite axis; depth uses box_mm Z bounds.
- Per open Z slab, intervals use exact circle intersections and the even-odd
  rule from exterior air (x = -inf), independent of axis sign (+1 or -1).
- Tangent cuts (|abs(y - cy) - r| <= eps) and coincident intersections
  (x[i+1] - x[i] <= eps) raise ValueError.
"""

from bisect import bisect_left
from collections.abc import Mapping, Sequence
import math
from typing import Any

_KEYS = ("body", "face", "origin_mm", "axis", "radius_mm", "box_mm")


def _real(val: Any, name: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"{name} must be a real number")
    out = float(val)
    if not math.isfinite(out):
        raise ValueError(f"{name} must be finite")
    return out


def _int(val: Any, name: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"{name} must be an int")
    return val


def _vec(val: Any, n: int, name: str) -> tuple[float, ...]:
    if not isinstance(val, (list, tuple)) or len(val) != n:
        raise ValueError(f"{name} must be a list/tuple of {n} numbers")
    return tuple(_real(v, f"{name}[{i}]") for i, v in enumerate(val))


def axial_sections(
    cylinders: Sequence[Mapping[str, Any]],
    y: float,
    *,
    eps: float = 1e-7,
) -> list[dict[str, Any]]:
    """Return sorted Z slabs and X material intervals on cut plane y (mm)."""
    tol = _real(eps, "eps")
    if tol <= 0.0:
        raise ValueError("eps must be positive")
    cut_y = _real(y, "y")
    if not isinstance(cylinders, (list, tuple)) or not cylinders:
        raise ValueError("cylinders must be a nonempty list of dicts")

    seen_faces: set[int] = set()
    raw_z: list[float] = []
    hits: list[tuple[float, float, float, float]] = []

    for idx, item in enumerate(cylinders):
        if not isinstance(item, Mapping):
            raise ValueError(f"cylinders[{idx}] must be a dict")
        for key in _KEYS:
            if key not in item:
                raise ValueError(f"cylinders[{idx}] missing key {key!r}")
        if _int(item["body"], f"cylinders[{idx}].body") != 0:
            raise ValueError("only single solid body 0 is supported")
        face = _int(item["face"], f"cylinders[{idx}].face")
        if face in seen_faces:
            raise ValueError(f"duplicate face id {face}")
        seen_faces.add(face)

        ox, oy, _ = _vec(item["origin_mm"], 3, f"cylinders[{idx}].origin_mm")
        ax, ay, az = _vec(item["axis"], 3, f"cylinders[{idx}].axis")
        if abs(ax) > tol or abs(ay) > tol or abs(abs(az) - 1.0) > tol:
            raise ValueError(f"face {face} axis must be [0, 0, +/-1]")
        r = _real(item["radius_mm"], f"cylinders[{idx}].radius_mm")
        if r <= 0.0:
            raise ValueError(f"face {face} radius_mm must be positive")

        xmin, ymin, zmin, xmax, ymax, zmax = _vec(item["box_mm"], 6, f"cylinders[{idx}].box_mm")
        if not (xmin < xmax and ymin < ymax and zmin < zmax):
            raise ValueError(f"face {face} box_mm must have positive extents")
        if zmax - zmin <= tol:
            raise ValueError(f"face {face} Z extent must exceed eps")
        if (
            abs(xmin - (ox - r)) > tol or abs(xmax - (ox + r)) > tol
            or abs(ymin - (oy - r)) > tol or abs(ymax - (oy + r)) > tol
        ):
            raise ValueError(f"face {face} is an incomplete cylindrical face")

        raw_z.extend((zmin, zmax))
        dy = abs(cut_y - oy)
        if abs(dy - r) <= tol:
            raise ValueError(f"cut y={cut_y} is tangent to face {face}")
        if dy < r:
            dx = math.sqrt((r - dy) * (r + dy))
            hits.append((zmin, zmax, ox - dx, ox + dx))

    if not hits:
        return []

    raw_z.sort()
    z_levels: list[float] = []
    cluster_hi: list[float] = []
    lo = hi = raw_z[0]
    for z in raw_z[1:]:
        if z - lo <= tol:
            hi = z
        else:
            z_levels.append(lo + 0.0 if lo == hi else lo + 0.5 * (hi - lo))
            cluster_hi.append(hi)
            lo = hi = z
    z_levels.append(lo + 0.0 if lo == hi else lo + 0.5 * (hi - lo))
    cluster_hi.append(hi)

    n_slabs = len(z_levels) - 1
    adds: list[list[int]] = [[] for _ in range(n_slabs)]
    rems: list[list[int]] = [[] for _ in range(n_slabs + 1)]
    for h_idx, (zmin, zmax, _, _) in enumerate(hits):
        adds[bisect_left(cluster_hi, zmin)].append(h_idx)
        rems[bisect_left(cluster_hi, zmax)].append(h_idx)

    active: dict[int, tuple[float, float]] = {}
    sections: list[dict[str, Any]] = []
    prev_mat: list[list[float]] = []
    for k in range(n_slabs):
        changed = False
        for h_idx in rems[k]:
            del active[h_idx]
            changed = True
        for h_idx in adds[k]:
            active[h_idx] = hits[h_idx][2:]
            changed = True
        if changed:
            xs = [x for pair in active.values() for x in pair]
            xs.sort()
            for i in range(len(xs) - 1):
                if xs[i + 1] - xs[i] <= tol:
                    raise ValueError(f"coincident intersections near x={xs[i]}")
            prev_mat = [[xs[i], xs[i + 1]] for i in range(0, len(xs), 2)]
        sections.append(
            {"z": [z_levels[k], z_levels[k + 1]], "material": [p.copy() for p in prev_mat]}
        )
    return sections
