"""Structural normalization for third-party CAD DXF sheets into 1:1 paper mm Model Space.

Handles three real-world CAD structures transparently without modifying core geometry kernels:
  1. Nested ``INSERT`` block recursive affine expansion (translate, rotate, mirror, scale, array)
     with DXF layer-0 / BYBLOCK attribute inheritance and cycle/depth guards.
  2. Paper Space (``67=1``) + ``VIEWPORT`` composition with Model Space (``67=0``) views,
     including viewport scaling, twist rotation, and analytic line/arc clipping.
  3. Enlarged or shifted Model Space drawing frames (e.g. 1:1 part inside a k-times enlarged
     ISO frame, common in CAXA / AutoCAD drafting), disambiguating 1:1 A1 vs 2x A3 via
     inner-margin ratios, title-block dimensions, and median text height.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import math
from pathlib import Path
from typing import Any

from drawing_io import get_tag, iter_pairs, with_blocks

Mat2D = tuple[float, float, float, float, float, float]  # (a, b, tx, c, d, ty)

_ISO_PAPERS: dict[str, tuple[float, float, float, float]] = {
    "A4": (297.0, 210.0, 25.0, 5.0),
    "A4V": (210.0, 297.0, 25.0, 5.0),
    "A3": (420.0, 297.0, 25.0, 5.0),
    "A2": (594.0, 420.0, 25.0, 10.0),
    "A1": (841.0, 594.0, 25.0, 10.0),
    "A0": (1189.0, 841.0, 25.0, 10.0),
}

_MAX_INSERT_DEPTH = 16
_MAX_ARRAY_CELLS = 256
_MAX_EXPANDED_ENTITIES = 100_000


def _sfloat(raw: Any, default: float | None = None) -> float | None:
    if raw is None or isinstance(raw, bool):
        return default
    try:
        v = float(str(raw).strip())
    except (ValueError, TypeError, OverflowError):
        return default
    return v if math.isfinite(v) else default


def _sint(raw: Any, default: int | None = None) -> int | None:
    if raw is None or isinstance(raw, bool):
        return default
    try:
        return int(float(str(raw).strip()))
    except (ValueError, TypeError, OverflowError):
        return default


def _flag(tags, code: int) -> bool:
    v = _sint(get_tag(tags, code, "0"), 0)
    return bool(v)


def _fmt(v: float) -> str:
    if abs(v) < 1e-11:
        v = 0.0
    return f"{v:.6f}".rstrip("0").rstrip(".")


# ---------------------------------------------------------------------------
# 2D Homogeneous Affine Matrix Helpers
# ---------------------------------------------------------------------------

def mat_identity() -> Mat2D:
    return (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)


def mat_mul(m1: Mat2D, m2: Mat2D) -> Mat2D:
    a1, b1, tx1, c1, d1, ty1 = m1
    a2, b2, tx2, c2, d2, ty2 = m2
    return (
        a1 * a2 + b1 * c2,
        a1 * b2 + b1 * d2,
        a1 * tx2 + b1 * ty2 + tx1,
        c1 * a2 + d1 * c2,
        c1 * b2 + d1 * d2,
        c1 * tx2 + d1 * ty2 + ty1,
    )


def mat_translate(dx: float, dy: float) -> Mat2D:
    return (1.0, 0.0, float(dx), 0.0, 1.0, float(dy))


def mat_scale(sx: float, sy: float) -> Mat2D:
    return (float(sx), 0.0, 0.0, 0.0, float(sy), 0.0)


def mat_rotate(deg: float) -> Mat2D:
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return (c, -s, 0.0, s, c, 0.0)


def mat_apply(m: Mat2D, x: float, y: float) -> tuple[float, float]:
    return (m[0] * x + m[1] * y + m[2], m[3] * x + m[4] * y + m[5])


def mat_vec(m: Mat2D, vx: float, vy: float) -> tuple[float, float]:
    return (m[0] * vx + m[1] * vy, m[3] * vx + m[4] * vy)


def _mat_metrics(m: Mat2D) -> tuple[float, float, float, bool]:
    """Return ``(sx_eff, sy_eff, det, is_uniform)``."""
    a, b, _, c, d, _ = m
    sx = math.hypot(a, c)
    sy = math.hypot(b, d)
    det = a * d - b * c
    dot = a * b + c * d
    is_unif = abs(sx - sy) <= 1e-4 * max(1.0, sx, sy) and abs(dot) <= 1e-4 * max(1.0, sx * sy)
    return sx, sy, det, is_unif


def _is_identity(m: Mat2D) -> bool:
    return (
        abs(m[0] - 1.0) < 1e-9 and abs(m[1]) < 1e-9 and abs(m[2]) < 1e-9
        and abs(m[3]) < 1e-9 and abs(m[4] - 1.0) < 1e-9 and abs(m[5]) < 1e-9
    )


# ---------------------------------------------------------------------------
# Block Base Point Extraction
# ---------------------------------------------------------------------------

def read_block_bases(path: Path | str) -> dict[str, tuple[float, float]]:
    """Read DXF BLOCK header base points (group 10/20) for each named block."""
    bases: dict[str, tuple[float, float]] = {}
    in_blocks = False
    pending_sec = False
    in_header = False
    cur_name: str | None = None
    bx = by = 0.0
    for code, val in iter_pairs(path):
        if not in_blocks:
            if pending_sec:
                if code == 2 and val == "BLOCKS":
                    in_blocks = True
                    pending_sec = False
                    continue
                pending_sec = (code == 0 and val == "SECTION")
            elif code == 0 and val == "SECTION":
                pending_sec = True
            continue
        if code == 0:
            if in_header and cur_name:
                bases[cur_name] = (bx, by)
            if val == "ENDSEC":
                break
            if val == "BLOCK":
                in_header = True
                cur_name = None
                bx = by = 0.0
            else:
                in_header = False
            continue
        if in_header:
            if code == 2 and cur_name is None:
                cur_name = val
            elif code == 10:
                bx = _sfloat(val, 0.0) or 0.0
            elif code == 20:
                by = _sfloat(val, 0.0) or 0.0
    return bases


# ---------------------------------------------------------------------------
# Entity Affine Transformation (Preserving DXF Tag Semantics)
# ---------------------------------------------------------------------------

def _replace_or_add(tags: list[tuple[int, str]], updates: dict[int, str]) -> list[tuple[int, str]]:
    seen: set[int] = set()
    out: list[tuple[int, str]] = []
    for k, v in tags:
        if k in updates:
            if k not in seen:
                out.append((k, updates[k]))
                seen.add(k)
        else:
            out.append((k, v))
    for k, v in updates.items():
        if k not in seen:
            out.append((k, v))
    return out


def _inherit_props(
    tags: list[tuple[int, str]],
    *,
    parent_layer: str | None = None,
    parent_ltype: str | None = None,
    parent_lw: str | None = None,
    new_handle: str | None = None,
    clear_paperspace: bool = False,
) -> list[tuple[int, str]]:
    updates: dict[int, str] = {}
    ly = str(get_tag(tags, 8, "0") or "0")
    if parent_layer and ly == "0":
        updates[8] = parent_layer
    lt = str(get_tag(tags, 6, "") or "").strip().upper()
    if parent_ltype and lt == "BYBLOCK":
        updates[6] = parent_ltype
    lw = _sint(get_tag(tags, 370), None)
    if parent_lw is not None and lw == -2:
        updates[370] = parent_lw
    if new_handle is not None:
        updates[5] = new_handle
    if clear_paperspace:
        updates[67] = "0"
    return _replace_or_add(tags, updates) if updates else list(tags)


def _transform_hatch_tags(tags: list[tuple[int, str]], m: Mat2D, sx_eff: float) -> list[tuple[int, str]]:
    """Transform DXF HATCH boundary vertices (polyline & line-edge paths) and scale spacing."""
    out: list[tuple[int, str]] = []
    i = 0
    n = len(tags)
    in_boundary = False
    while i < n:
        k, v = tags[i]
        if k == 91:
            in_boundary = True
            out.append((k, v))
            i += 1
            continue
        if k == 75:  # hatch style follows boundary paths
            in_boundary = False
        if k == 41 and not in_boundary:
            sp = _sfloat(v)
            out.append((k, _fmt(sp * sx_eff) if sp is not None and sp > 0 else v))
            i += 1
            continue
        if in_boundary and k in (10, 11) and i + 1 < n and tags[i + 1][0] == k + 10:
            x = _sfloat(v)
            y = _sfloat(tags[i + 1][1])
            if x is not None and y is not None:
                nx, ny = mat_apply(m, x, y)
                out.append((k, _fmt(nx)))
                out.append((k + 10, _fmt(ny)))
                i += 2
                continue
        out.append((k, v))
        i += 1
    return out


def transform_entity(
    entity: dict[str, Any],
    m: Mat2D,
    *,
    blocks_src: dict[str, list[dict[str, Any]]] | None = None,
    blocks_dst: dict[str, list[dict[str, Any]]] | None = None,
    parent_layer: str | None = None,
    parent_ltype: str | None = None,
    parent_lw: str | None = None,
    handle_prefix: str = "",
    clear_paperspace: bool = False,
) -> dict[str, Any] | None:
    """Apply 2D affine matrix ``m`` to one DXF entity, returning a transformed copy."""
    kind = entity.get("kind", "")
    orig_tags = list(entity.get("tags", ()))
    orig_h = str(get_tag(orig_tags, 5, "") or "")
    new_h = f"{handle_prefix}{orig_h}" if handle_prefix else (orig_h or None)
    tags = _inherit_props(
        orig_tags,
        parent_layer=parent_layer,
        parent_ltype=parent_ltype,
        parent_lw=parent_lw,
        new_handle=new_h,
        clear_paperspace=clear_paperspace,
    )
    if _is_identity(m):
        return {"kind": kind, "tags": tags}

    sx_eff, sy_eff, det, is_unif = _mat_metrics(m)
    if sx_eff <= 1e-12 or sy_eff <= 1e-12:
        return None
    rot_add = math.degrees(math.atan2(m[3], m[0]))

    if kind == "LINE":
        x0, y0 = _sfloat(get_tag(tags, 10)), _sfloat(get_tag(tags, 20))
        x1, y1 = _sfloat(get_tag(tags, 11)), _sfloat(get_tag(tags, 21))
        if None in (x0, y0, x1, y1):
            return None
        nx0, ny0 = mat_apply(m, x0, y0)
        nx1, ny1 = mat_apply(m, x1, y1)
        return {"kind": "LINE", "tags": _replace_or_add(tags, {10: _fmt(nx0), 20: _fmt(ny0), 11: _fmt(nx1), 21: _fmt(ny1)})}

    if kind == "LWPOLYLINE":
        xs = [_sfloat(v) for k, v in tags if k == 10]
        ys = [_sfloat(v) for k, v in tags if k == 20]
        if len(xs) != len(ys) or not xs or any(v is None for v in xs + ys):
            return None
        new_pts = [mat_apply(m, x, y) for x, y in zip(xs, ys)]
        ix = iy = 0
        out_tags: list[tuple[int, str]] = []
        for k, v in tags:
            if k == 10:
                out_tags.append((10, _fmt(new_pts[ix][0])))
                ix += 1
            elif k == 20:
                out_tags.append((20, _fmt(new_pts[iy][1])))
                iy += 1
            elif k == 42 and det < 0:
                bv = _sfloat(v, 0.0) or 0.0
                out_tags.append((42, _fmt(-bv)))
            else:
                out_tags.append((k, v))
        return {"kind": "LWPOLYLINE", "tags": out_tags}

    if kind in ("CIRCLE", "ARC"):
        cx, cy = _sfloat(get_tag(tags, 10)), _sfloat(get_tag(tags, 20))
        r = _sfloat(get_tag(tags, 40))
        if None in (cx, cy, r) or r <= 0:
            return None
        if is_unif:
            ncx, ncy = mat_apply(m, cx, cy)
            nr = r * sx_eff
            updates = {10: _fmt(ncx), 20: _fmt(ncy), 40: _fmt(nr)}
            if kind == "ARC":
                a0 = _sfloat(get_tag(tags, 50), 0.0)
                a1 = _sfloat(get_tag(tags, 51), 0.0)
                if a0 is None or a1 is None:
                    return None
                if a1 <= a0:
                    a1 += 360.0
                am = 0.5 * (a0 + a1)
                p0 = mat_apply(m, cx + r * math.cos(math.radians(a0)), cy + r * math.sin(math.radians(a0)))
                pm = mat_apply(m, cx + r * math.cos(math.radians(am)), cy + r * math.sin(math.radians(am)))
                p1 = mat_apply(m, cx + r * math.cos(math.radians(a1)), cy + r * math.sin(math.radians(a1)))
                na0 = math.degrees(math.atan2(p0[1] - ncy, p0[0] - ncx)) % 360.0
                nam = math.degrees(math.atan2(pm[1] - ncy, pm[0] - ncx)) % 360.0
                na1 = math.degrees(math.atan2(p1[1] - ncy, p1[0] - ncx)) % 360.0
                # Choose CCW start->end so midpoint lies on the CCW sweep (handles arbitrary mirror + rotation!)
                if (nam - na0) % 360.0 <= (na1 - na0) % 360.0 + 0.5:
                    updates[50], updates[51] = _fmt(na0), _fmt(na1)
                else:
                    updates[50], updates[51] = _fmt(na1), _fmt(na0)
            return {"kind": kind, "tags": _replace_or_add(tags, updates)}
        # Non-uniform scale -> sample ellipse into LWPOLYLINE
        if kind == "CIRCLE":
            a0, a1, nseg, closed = 0.0, 360.0, 64, True
        else:
            a0 = _sfloat(get_tag(tags, 50), 0.0) or 0.0
            a1 = _sfloat(get_tag(tags, 51), 0.0) or 0.0
            if a1 <= a0:
                a1 += 360.0
            nseg, closed = max(16, int(math.ceil((a1 - a0) / 6.0))), False
        pts = [
            mat_apply(m, cx + r * math.cos(math.radians(ang)), cy + r * math.sin(math.radians(ang)))
            for i in range(nseg if closed else nseg + 1)
            for ang in (a0 + (a1 - a0) * i / nseg,)
        ]
        keep = [(k, v) for k, v in tags if k in (5, 6, 8, 60, 62, 67, 370)]
        keep.append((90, str(len(pts))))
        keep.append((70, "1" if closed else "0"))
        for px, py in pts:
            keep.append((10, _fmt(px)))
            keep.append((20, _fmt(py)))
        return {"kind": "LWPOLYLINE", "tags": keep}

    if kind == "SOLID":
        updates: dict[int, str] = {}
        for cx_k, cy_k in ((10, 20), (11, 21), (12, 22), (13, 23)):
            px, py = _sfloat(get_tag(tags, cx_k)), _sfloat(get_tag(tags, cy_k))
            if px is not None and py is not None:
                nx, ny = mat_apply(m, px, py)
                updates[cx_k], updates[cy_k] = _fmt(nx), _fmt(ny)
        return {"kind": "SOLID", "tags": _replace_or_add(tags, updates)}

    if kind in ("MTEXT", "TEXT"):
        x0, y0 = _sfloat(get_tag(tags, 10)), _sfloat(get_tag(tags, 20))
        if None in (x0, y0):
            return None
        nx0, ny0 = mat_apply(m, x0, y0)
        updates = {10: _fmt(nx0), 20: _fmt(ny0)}
        th = _sfloat(get_tag(tags, 40))
        if th is not None and th > 0:
            updates[40] = _fmt(th * sy_eff)
        if kind == "MTEXT":
            wb = _sfloat(get_tag(tags, 41))
            if wb is not None and wb > 0:
                updates[41] = _fmt(wb * sx_eff)
            dx_d, dy_d = _sfloat(get_tag(tags, 11)), _sfloat(get_tag(tags, 21))
            if dx_d is not None and dy_d is not None and (abs(dx_d) > 1e-12 or abs(dy_d) > 1e-12):
                ndx, ndy = mat_vec(m, dx_d, dy_d)
                L = math.hypot(ndx, ndy) or 1.0
                updates[11], updates[21] = _fmt(ndx / L), _fmt(ndy / L)
            else:
                rot = _sfloat(get_tag(tags, 50), 0.0) or 0.0
                updates[50] = _fmt((rot + rot_add) % 360.0)
        else:
            ax, ay = _sfloat(get_tag(tags, 11)), _sfloat(get_tag(tags, 21))
            if ax is not None and ay is not None:
                nax, nay = mat_apply(m, ax, ay)
                updates[11], updates[21] = _fmt(nax), _fmt(nay)
            rot = _sfloat(get_tag(tags, 50), 0.0) or 0.0
            updates[50] = _fmt((rot + rot_add) % 360.0)
        return {"kind": kind, "tags": _replace_or_add(tags, updates)}

    if kind == "SPLINE":
        out_tags = []
        i = 0
        n = len(tags)
        while i < n:
            k, v = tags[i]
            if k in (10, 11) and i + 1 < n and tags[i + 1][0] == k + 10:
                px, py = _sfloat(v), _sfloat(tags[i + 1][1])
                if px is not None and py is not None:
                    nx, ny = mat_apply(m, px, py)
                    out_tags.append((k, _fmt(nx)))
                    out_tags.append((k + 10, _fmt(ny)))
                    i += 2
                    continue
            out_tags.append((k, v))
            i += 1
        return {"kind": "SPLINE", "tags": out_tags}

    if kind == "HATCH":
        return {"kind": "HATCH", "tags": _transform_hatch_tags(tags, m, sx_eff)}

    if kind == "DIMENSION":
        updates = {}
        # If cached measurement (42) is absent on a linear dim and scale != 1, preserve original model length
        if get_tag(tags, 42) is None and abs(sx_eff - 1.0) > 1e-6:
            dk = (_sint(get_tag(tags, 70, "0"), 0) or 0) & 15
            if dk in (0, 1):
                p13, p23 = _sfloat(get_tag(tags, 13)), _sfloat(get_tag(tags, 23))
                p14, p24 = _sfloat(get_tag(tags, 14)), _sfloat(get_tag(tags, 24))
                ang = _sfloat(get_tag(tags, 50), 0.0) or 0.0
                if None not in (p13, p23, p14, p24):
                    dx_d, dy_d = p14 - p13, p24 - p23
                    th_r = math.radians(ang)
                    orig_m = math.hypot(dx_d, dy_d) if dk == 1 else abs(dx_d * math.cos(th_r) + dy_d * math.sin(th_r))
                    updates[42] = _fmt(orig_m)
        for cx_k, cy_k in ((10, 20), (11, 21), (13, 23), (14, 24), (15, 25)):
            px, py = _sfloat(get_tag(tags, cx_k)), _sfloat(get_tag(tags, cy_k))
            if px is not None and py is not None:
                nx, ny = mat_apply(m, px, py)
                updates[cx_k], updates[cy_k] = _fmt(nx), _fmt(ny)
        # Clone and transform anonymous *D* block so downstream text/arrow checks stay exact
        bname = str(get_tag(tags, 2, "") or "")
        if bname and blocks_src is not None and blocks_dst is not None and bname in blocks_src:
            new_bname = f"{bname}__N{len(blocks_dst)}" if bname in blocks_dst else bname
            t_parts: list[dict[str, Any]] = []
            for part in blocks_src[bname]:
                tp = transform_entity(part, m, clear_paperspace=clear_paperspace)
                if tp is not None:
                    t_parts.append(tp)
            blocks_dst[new_bname] = t_parts
            updates[2] = new_bname
        return {"kind": "DIMENSION", "tags": _replace_or_add(tags, updates)}

    return {"kind": kind, "tags": tags}


# ---------------------------------------------------------------------------
# Stage A: Nested INSERT Recursive Expansion
# ---------------------------------------------------------------------------

class NormalizationError(ValueError):
    """Incomplete geometry must not reach a pass decision."""


def _count_entity(stats):
    if stats is not None:
        stats["emitted"] = stats.get("emitted", 0) + 1
        if stats["emitted"] > _MAX_EXPANDED_ENTITIES:
            raise NormalizationError(f"ENTITY_LIMIT: more than {_MAX_EXPANDED_ENTITIES} expanded entities")


def _expand_entity_list(
    entities: list[dict[str, Any]],
    blocks_src: dict[str, list[dict[str, Any]]],
    blocks_dst: dict[str, list[dict[str, Any]]],
    block_bases: dict[str, tuple[float, float]],
    *,
    parent_mat: Mat2D = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0),
    parent_layer: str | None = None,
    parent_ltype: str | None = None,
    parent_lw: str | None = None,
    handle_prefix: str = "",
    clear_paperspace: bool = False,
    expand_predicate=None,
    depth: int = 0,
    active_blocks: frozenset[str] = frozenset(),
    stats: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for idx, ent in enumerate(entities):
        tags = ent.get("tags", ())
        if _flag(tags, 60):
            continue
        kind = ent.get("kind", "")
        if stats is not None:
            # Limit traversal as well as emitted geometry across the entire tree.
            stats["visited"] = stats.get("visited", 0) + 1
            if stats["visited"] > 2 * _MAX_EXPANDED_ENTITIES:
                raise NormalizationError("ENTITY_LIMIT: block traversal budget exhausted")
        if kind == "INSERT":
            bname = str(get_tag(tags, 2, "") or "")
            should_expand = expand_predicate(ent, blocks_src) if callable(expand_predicate) else True
            if should_expand and bname not in blocks_src:
                raise NormalizationError(f"UNRESOLVED_INSERT: {bname}")
            if should_expand and bname in blocks_src and depth >= _MAX_INSERT_DEPTH:
                raise NormalizationError(f"DEPTH_LIMIT: {bname} exceeds {_MAX_INSERT_DEPTH}")
            if should_expand and bname in active_blocks and stats is not None:
                stats["cycles"] = stats.get("cycles", 0) + 1
            if (
                should_expand
                and bname
                and bname in blocks_src
                and bname not in active_blocks
                and depth < _MAX_INSERT_DEPTH
            ):
                dx = _sfloat(get_tag(tags, 10), 0.0) or 0.0
                dy = _sfloat(get_tag(tags, 20), 0.0) or 0.0
                sx = _sfloat(get_tag(tags, 41), 1.0)
                sy = _sfloat(get_tag(tags, 42), 1.0)
                if sx is None or sy is None or abs(sx) < 1e-12 or abs(sy) < 1e-12:
                    raise NormalizationError(f"INVALID_SCALE: {bname}")
                rot = _sfloat(get_tag(tags, 50), 0.0) or 0.0
                cols = _sint(get_tag(tags, 70, "1"))
                rows = _sint(get_tag(tags, 71, "1"))
                if not cols or not rows or cols < 0 or rows < 0:
                    raise NormalizationError(f"INVALID_ARRAY: {bname}")
                col_sp = _sfloat(get_tag(tags, 44), 0.0) or 0.0
                row_sp = _sfloat(get_tag(tags, 45), 0.0) or 0.0
                if cols * rows > _MAX_ARRAY_CELLS:
                    raise NormalizationError(
                        f"ARRAY_LIMIT: {bname} skipped {cols * rows} cells ({cols}x{rows}, limit {_MAX_ARRAY_CELLS})"
                    )
                bx, by = block_bases.get(bname, (0.0, 0.0))

                ins_ly = str(get_tag(tags, 8, "0") or "0")
                eff_ly = parent_layer if (ins_ly == "0" and parent_layer) else ins_ly
                ins_lt = str(get_tag(tags, 6, "") or "").strip().upper()
                eff_lt = parent_ltype if (ins_lt in ("", "BYBLOCK") and parent_ltype) else (ins_lt or None)
                ins_lw = get_tag(tags, 370)
                eff_lw = parent_lw if (ins_lw is None or _sint(ins_lw) == -2) else str(ins_lw)
                ins_h = str(get_tag(tags, 5, f"I{idx}") or f"I{idx}")

                if stats is not None:
                    stats["inserts_expanded"] = stats.get("inserts_expanded", 0) + 1
                    stats["max_insert_depth"] = max(stats.get("max_insert_depth", 0), depth + 1)

                r_rad = math.radians(rot)
                cr, sr = math.cos(r_rad), math.sin(r_rad)
                for rr in range(rows):
                    for cc in range(cols):
                        ox = dx + cc * col_sp * cr - rr * row_sp * sr
                        oy = dy + cc * col_sp * sr + rr * row_sp * cr
                        m_ins = mat_mul(
                            mat_translate(ox, oy),
                            mat_mul(mat_rotate(rot), mat_mul(mat_scale(sx, sy), mat_translate(-bx, -by))),
                        )
                        m_tot = mat_mul(parent_mat, m_ins)
                        cell_tag = f"[{rr},{cc}]" if (rows > 1 or cols > 1) else ""
                        sub = _expand_entity_list(
                            blocks_src[bname],
                            blocks_src,
                            blocks_dst,
                            block_bases,
                            parent_mat=m_tot,
                            parent_layer=eff_ly,
                            parent_ltype=eff_lt,
                            parent_lw=eff_lw,
                            handle_prefix=f"{handle_prefix}{ins_h}{cell_tag}/",
                            clear_paperspace=clear_paperspace,
                            expand_predicate=None,  # Always recursively expand inner INSERTs
                            depth=depth + 1,
                            active_blocks=active_blocks | {bname},
                            stats=stats,
                        )
                        out.extend(sub)
                continue
            _count_entity(stats)
            # Preserve unexpanded INSERT (transformed if parent_mat != identity)
            if not _is_identity(parent_mat):
                dx = _sfloat(get_tag(tags, 10), 0.0) or 0.0
                dy = _sfloat(get_tag(tags, 20), 0.0) or 0.0
                nx, ny = mat_apply(parent_mat, dx, dy)
                sx_e, sy_e, _, _ = _mat_metrics(parent_mat)
                sx = (_sfloat(get_tag(tags, 41), 1.0) or 1.0) * sx_e
                sy = (_sfloat(get_tag(tags, 42), 1.0) or 1.0) * sy_e
                rot = (_sfloat(get_tag(tags, 50), 0.0) or 0.0) + math.degrees(math.atan2(parent_mat[3], parent_mat[0]))
                nt = _replace_or_add(
                    list(tags),
                    {10: _fmt(nx), 20: _fmt(ny), 41: _fmt(sx), 42: _fmt(sy), 50: _fmt(rot % 360.0)},
                )
                if clear_paperspace:
                    nt = _replace_or_add(nt, {67: "0"})
                out.append({"kind": "INSERT", "tags": nt})
            else:
                out.append(ent)
            continue

        te = transform_entity(
            ent,
            parent_mat,
            blocks_src=blocks_src,
            blocks_dst=blocks_dst,
            parent_layer=parent_layer,
            parent_ltype=parent_ltype,
            parent_lw=parent_lw,
            handle_prefix=handle_prefix,
            clear_paperspace=clear_paperspace,
        )
        if te is None:
            raise NormalizationError(f"INVALID_TRANSFORM: {kind}")
        _count_entity(stats)
        out.append(te)
    return out


def _needs_expansion(ent, blocks, bases):
    name = get_tag(ent["tags"], 2, "")
    return ((bases or {}).get(name, (0., 0.)) != (0., 0.)
            or _insert_is_nested_or_transformed(ent, blocks))


def _insert_is_nested_or_transformed(ent: dict[str, Any], blocks: dict[str, list[dict[str, Any]]]) -> bool:
    t = ent.get("tags", ())
    bname = str(get_tag(t, 2, "") or "")
    if not bname or bname not in blocks:
        return True
    rot = _sfloat(get_tag(t, 50), 0.0) or 0.0
    sx = _sfloat(get_tag(t, 41), 1.0)
    sy = _sfloat(get_tag(t, 42), 1.0)
    cols = _sint(get_tag(t, 70, "1"))
    rows = _sint(get_tag(t, 71, "1"))
    if abs(rot) > 1e-6 or sx is None or sy is None or sx <= 0 or sy <= 0 or cols != 1 or rows != 1:
        return True
    # Check if block itself contains a nested INSERT
    return any(p.get("kind") == "INSERT" for p in blocks.get(bname, ()))


# ---------------------------------------------------------------------------
# Stage B: Paper Space (67=1) + VIEWPORT Composition & Clipping
# ---------------------------------------------------------------------------

def _clip_line_to_box(
    x0: float, y0: float, x1: float, y1: float, box: tuple[float, float, float, float]
) -> tuple[float, float, float, float] | None:
    """Liang-Barsky exact line segment clipping against axis-aligned viewport box."""
    xmin, ymin, xmax, ymax = box
    dx, dy = x1 - x0, y1 - y0
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x0 - xmin), (dx, xmax - x0), (-dy, y0 - ymin), (dy, ymax - y0)):
        if abs(p) < 1e-12:
            if q < -1e-9:
                return None
        else:
            r = q / p
            if p < 0:
                if r > t1:
                    return None
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return None
                if r < t1:
                    t1 = r
    nx0, ny0 = x0 + t0 * dx, y0 + t0 * dy
    nx1, ny1 = x0 + t1 * dx, y0 + t1 * dy
    if math.hypot(nx1 - nx0, ny1 - ny0) < 1e-6:
        return None
    return (nx0, ny0, nx1, ny1)


def _entity_bbox(ent: dict[str, Any]) -> tuple[float, float, float, float] | None:
    kind = ent.get("kind", "")
    t = ent.get("tags", ())
    if kind == "LINE":
        xs = [_sfloat(get_tag(t, 10)), _sfloat(get_tag(t, 11))]
        ys = [_sfloat(get_tag(t, 20)), _sfloat(get_tag(t, 21))]
        if any(v is None for v in xs + ys):
            return None
        return (min(xs), min(ys), max(xs), max(ys))
    if kind in ("LWPOLYLINE", "SPLINE"):
        xs = [_sfloat(v) for k, v in t if k == 10]
        ys = [_sfloat(v) for k, v in t if k == 20]
        if not xs or len(xs) != len(ys) or any(v is None for v in xs + ys):
            return None
        return (min(xs), min(ys), max(xs), max(ys))
    if kind in ("CIRCLE", "ARC"):
        cx, cy, r = _sfloat(get_tag(t, 10)), _sfloat(get_tag(t, 20)), _sfloat(get_tag(t, 40))
        if None in (cx, cy, r) or r <= 0:
            return None
        return (cx - r, cy - r, cx + r, cy + r)
    if kind in ("MTEXT", "TEXT"):
        from drawing_profile import text_envelope
        envelope = text_envelope(t, kind=kind)
        if envelope is not None and not envelope.is_empty:
            return envelope.bounds
        x, y = _sfloat(get_tag(t, 10)), _sfloat(get_tag(t, 20))
        if None in (x, y):
            return None
        return (x, y, x, y)
    if kind == "SOLID":
        xs = [_sfloat(get_tag(t, c)) for c in (10, 11, 12)]
        ys = [_sfloat(get_tag(t, c)) for c in (20, 21, 22)]
        if any(v is None for v in xs + ys):
            return None
        return (min(xs), min(ys), max(xs), max(ys))
    if kind == "DIMENSION":
        pts_x = [_sfloat(get_tag(t, c)) for c in (10, 11, 13, 14, 15)]
        pts_y = [_sfloat(get_tag(t, c)) for c in (20, 21, 23, 24, 25)]
        xs = [v for v in pts_x if v is not None]
        ys = [v for v in pts_y if v is not None]
        return (min(xs), min(ys), max(xs), max(ys)) if (xs and ys) else None
    if kind == "HATCH":
        xs = [_sfloat(v) for k, v in t if k in (10, 11)]
        ys = [_sfloat(v) for k, v in t if k in (20, 21)]
        xs = [v for v in xs if v is not None]
        ys = [v for v in ys if v is not None]
        return (min(xs), min(ys), max(xs), max(ys)) if (xs and ys) else None
    return None


def _visible_angles(cx, cy, r, start, sweep, clip):
    """Split the CCW interval at rectangle crossings, retaining analytic arcs."""
    left, bottom, right, top = clip
    cuts = {0., sweep}
    for offset, phase in ((left-cx, 0.), (right-cx, 0.), (bottom-cy, 90.), (top-cy, 90.)):
        if abs(offset) <= r:
            alpha = math.degrees(math.acos(offset/r))
            for angle in (phase-alpha, phase+alpha):
                d = (angle-start) % 360
                if 1e-9 < d < sweep-1e-9:
                    cuts.add(d)
    spans = []
    ordered = sorted(cuts)
    for a, b in zip(ordered, ordered[1:]):
        mid = math.radians(start + (a+b)/2)
        if left <= cx+r*math.cos(mid) <= right and bottom <= cy+r*math.sin(mid) <= top:
            if spans and spans[-1][1] == a:
                spans[-1] = (spans[-1][0], b)
            else:
                spans.append((a, b))
    if sweep == 360 and len(spans) > 1 and spans[0][0] == 0 and spans[-1][1] == 360:
        spans = [(spans[-1][0], 360+spans[0][1]), *spans[1:-1]]
    return [(start+a, start+b) for a, b in spans if b-a > 1e-9]


def _viewport_pieces(ent, clip):
    tags, kind = ent["tags"], ent["kind"]
    bb = _entity_bbox(ent)
    if bb is None:
        raise NormalizationError(f"UNSUPPORTED_VIEWPORT_ENTITY: {kind}")
    if kind == "LWPOLYLINE" and any(k == 42 and float(v) for k, v in tags):
        raise NormalizationError("UNSUPPORTED_VIEWPORT_ENTITY: polyline bulge")
    if bb[2] < clip[0] or bb[0] > clip[2] or bb[3] < clip[1] or bb[1] > clip[3]:
        return
    if bb[0] >= clip[0] and bb[1] >= clip[1] and bb[2] <= clip[2] and bb[3] <= clip[3]:
        yield ent
        return
    handle = get_tag(tags, 5, "")
    if kind in ("ARC", "CIRCLE"):
        cx, cy, r = (float(get_tag(tags, k)) for k in (10, 20, 40))
        start = float(get_tag(tags, 50, 0))
        sweep = 360. if kind == "CIRCLE" else (float(get_tag(tags, 51))-start) % 360
        if not r > 0 or not sweep:
            raise NormalizationError("INVALID_VIEWPORT_ARC")
        for i, (a, b) in enumerate(_visible_angles(cx, cy, r, start, sweep, clip)):
            if b-a >= 360-1e-9:
                yield ent
                continue
            data = list(tags)
            if kind == "CIRCLE" and (100, "AcDbCircle") in tags:
                data.append((100, "AcDbArc"))
            updates = {5: f"{handle}#{i}", 50: _fmt(a % 360), 51: _fmt(b % 360)}
            yield {"kind": "ARC", "tags": _replace_or_add(data, updates)}
        return
    if kind == "LINE":
        points = [(float(get_tag(tags, k)), float(get_tag(tags, k+10))) for k in (10, 11)]
    elif kind == "LWPOLYLINE":
        points = list(zip(*[[float(v) for k, v in tags if k == code] for code in (10, 20)]))
        if int(get_tag(tags, 70, 0)) & 1:
            points.append(points[0])
        tags = [(k, v) for k, v in tags if k not in (10, 20, 40, 41, 42, 43, 70, 90, 91, 100)]
    else:
        raise NormalizationError(f"UNSUPPORTED_VIEWPORT_CLIP: {kind}")
    for i, (p, q) in enumerate(zip(points, points[1:])):
        line = _clip_line_to_box(*p, *q, clip)
        if line is not None and math.dist(line[:2], line[2:]) > 1e-9:
            updates = dict(zip((10, 20, 11, 21), map(_fmt, line)))
            if kind == "LWPOLYLINE":
                updates[5] = f"{handle}#{i}"
            yield {"kind": "LINE", "tags": _replace_or_add(tags, updates)}


def _select_layout(entities, requested):
    def layout(e):
        tags = e["tags"]
        return str(get_tag(tags, 410, "")).strip().casefold() if _flag(tags, 67) else None

    keys = {layout(e) for e in entities if not _flag(e["tags"], 60)} - {None}
    if requested is not None:
        key = requested.strip().casefold()
        if not key or key not in keys:
            raise NormalizationError(f"UNKNOWN_LAYOUT: {requested}")
        if "" in keys:
            raise NormalizationError("AMBIGUOUS_LAYOUT: paper entities without group 410")
        return [e for e in entities if layout(e) in (None, key)], key
    if len(keys) > 1:
        raise NormalizationError(f"AMBIGUOUS_LAYOUT: specify --layout-name from {sorted(keys)}")
    return entities, next(iter(keys), None)


def _parse_viewports(ps_entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    vps: list[dict[str, Any]] = []
    for e in ps_entities:
        if e.get("kind") != "VIEWPORT":
            continue
        t = e.get("tags", ())
        if _flag(t, 60):
            continue
        vp_id = _sint(get_tag(t, 69, "0"), 0) or 0
        if vp_id < 2:  # ID 1 is the Paper Space layout itself
            continue
        status = _sint(get_tag(t, 68, "1"), 1)
        if status is not None and status <= 0:
            continue
        flags = _sint(get_tag(t, 90), 0) or 0
        direction = tuple(_sfloat(get_tag(t, c), d) for c, d in ((16, 0.), (26, 0.), (36, 1.)))
        if (get_tag(t, 340) or get_tag(t, 331) or flags & (1 | 65536)
                or direction != (0., 0., 1.)):
            raise NormalizationError(f"UNSUPPORTED_VIEWPORT: {vp_id} clipping, perspective, direction or frozen layers")
        pcx, pcy = _sfloat(get_tag(t, 10)), _sfloat(get_tag(t, 20))
        pw, ph = _sfloat(get_tag(t, 40)), _sfloat(get_tag(t, 41))
        mh = _sfloat(get_tag(t, 45))
        if None in (pcx, pcy, pw, ph, mh) or pw <= 0 or ph <= 0 or mh <= 0:
            raise NormalizationError(f"INVALID_VIEWPORT: {vp_id}")
        tx = _sfloat(get_tag(t, 17), 0.0) or 0.0
        ty = _sfloat(get_tag(t, 27), 0.0) or 0.0
        cx_dcs = _sfloat(get_tag(t, 12), 0.0) or 0.0
        cy_dcs = _sfloat(get_tag(t, 22), 0.0) or 0.0
        twist = _sfloat(get_tag(t, 51), 0.0) or 0.0
        dcx, dcy = mat_apply(mat_rotate(-twist), cx_dcs, cy_dcs)
        mcx, mcy = tx + dcx, ty + dcy
        k = ph / mh
        m_vp = mat_mul(
            mat_translate(pcx, pcy),
            mat_mul(mat_rotate(twist), mat_mul(mat_scale(k, k), mat_translate(-mcx, -mcy))),
        )
        vp_box = (pcx - pw * 0.5, pcy - ph * 0.5, pcx + pw * 0.5, pcy + ph * 0.5)
        vps.append(
            {
                "id": vp_id,
                "paper_box": [round(v, 4) for v in vp_box],
                "scale": round(k, 6),
                "model_center": [round(mcx, 4), round(mcy, 4)],
                "twist_deg": round(twist, 4),
                "matrix": m_vp,
                "clip": vp_box,
            }
        )
    return vps


# ---------------------------------------------------------------------------
# Stage C: Model Space Enlarged / Shifted Frame Detection & Normalization
# ---------------------------------------------------------------------------

def _collect_rectangles(entities: list[dict[str, Any]]) -> list[tuple[float, float, float, float]]:
    rects: list[tuple[float, float, float, float]] = []
    hlines: dict[str, list[tuple[float, float, float]]] = {}
    vlines: dict[str, list[tuple[float, float, float]]] = {}
    for e in entities:
        t = e.get("tags", ())
        if _flag(t, 60) or _flag(t, 67):
            continue
        k = e.get("kind", "")
        if k == "LWPOLYLINE":
            if any((_sfloat(v) or 0.0) != 0.0 for c, v in t if c == 42):
                continue
            xs = [_sfloat(v) for c, v in t if c == 10]
            ys = [_sfloat(v) for c, v in t if c == 20]
            if len(xs) != len(ys) or any(v is None for v in xs + ys):
                continue
            pts = list(zip(xs, ys))
            closed = bool((_sint(get_tag(t, 70, "0"), 0) or 0) & 1)
            if len(pts) == 5 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 1e-3:
                pts = pts[:4]
                closed = True
            if len(pts) != 4 or not closed:
                continue
            x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
            y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
            if x1 - x0 >= 20.0 and y1 - y0 >= 20.0:
                corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
                if all(min(math.hypot(px - cx, py - cy) for cx, cy in corners) <= max(0.5, 0.002 * (x1 - x0)) for px, py in pts):
                    rects.append((x0, y0, x1, y1))
        elif k == "LINE":
            x0, y0 = _sfloat(get_tag(t, 10)), _sfloat(get_tag(t, 20))
            x1, y1 = _sfloat(get_tag(t, 11)), _sfloat(get_tag(t, 21))
            if None in (x0, y0, x1, y1):
                continue
            ly = str(get_tag(t, 8, "0") or "0")
            if abs(y1 - y0) <= 0.1 and abs(x1 - x0) >= 80.0:
                hlines.setdefault(ly, []).append((y0, min(x0, x1), max(x0, x1)))
            elif abs(x1 - x0) <= 0.1 and abs(y1 - y0) >= 80.0:
                vlines.setdefault(ly, []).append((x0, min(y0, y1), max(y0, y1)))
    # Reconstruct 4-LINE rectangles on the same layer
    for ly, hs in hlines.items():
        vs = vlines.get(ly, ())
        if len(hs) < 2 or len(vs) < 2 or len(hs) > 80 or len(vs) > 80:
            continue
        for i in range(len(hs)):
            y0, xa0, xa1 = hs[i]
            for j in range(i + 1, len(hs)):
                y1, xb0, xb1 = hs[j]
                if abs(xa0 - xb0) > 1.0 or abs(xa1 - xb1) > 1.0 or abs(y1 - y0) < 20.0:
                    continue
                ylo, yhi = min(y0, y1), max(y0, y1)
                xlo, xhi = 0.5 * (xa0 + xb0), 0.5 * (xa1 + xb1)
                has_l = any(abs(vx - xlo) <= 1.0 and abs(vy0 - ylo) <= 1.0 and abs(vy1 - yhi) <= 1.0 for vx, vy0, vy1 in vs)
                has_r = any(abs(vx - xhi) <= 1.0 and abs(vy0 - ylo) <= 1.0 and abs(vy1 - yhi) <= 1.0 for vx, vy0, vy1 in vs)
                if has_l and has_r:
                    rects.append((xlo, ylo, xhi, yhi))
    return rects


def _detect_scaled_or_shifted_frame(
    entities: list[dict[str, Any]],
    expected_paper: str | None = None,
) -> dict[str, Any] | None:
    """Detect whether Model Space uses an enlarged k-times frame or shifted origin.

    Disambiguates real 1:1 A1 (841x594, margins 25/10, TB 180x56) from 2x enlarged A3
    (840x594, margins 50/10, TB 360x112) using margin ratios, titleblock size, and text height.
    """
    rects = _collect_rectangles(entities)
    if not rects:
        return None
    text_hs = sorted(
        h
        for e in entities
        if e.get("kind") in ("MTEXT", "TEXT") and not _flag(e.get("tags", ()), 60)
        for h in (_sfloat(get_tag(e.get("tags", ()), 40)),)
        if h is not None and h > 0.1
    )
    med_h = text_hs[len(text_hs) // 2] if text_hs else None

    best: tuple[float, dict[str, Any]] | None = None
    for rb in rects:
        rw, rh = rb[2] - rb[0], rb[3] - rb[1]
        for pname, (pw, ph, ma, mc) in _ISO_PAPERS.items():
            # Test rb as outer paper trim (pw*k, ph*k) OR as inner border ((pw-ma-mc)*k, (ph-2*mc)*k)
            for as_outer in (True, False):
                tw_ref = pw if as_outer else (pw - ma - mc)
                th_ref = ph if as_outer else (ph - 2.0 * mc)
                kx = rw / tw_ref
                ky = rh / th_ref
                if not (0.2 <= kx <= 50.0) or abs(kx - ky) / max(kx, ky) > 0.015:
                    continue
                k = 0.5 * (kx + ky)
                # Snap to exact clean scale when within 0.8%
                for clean_k in (0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 10.0, 20.0):
                    if abs(k - clean_k) / clean_k <= 0.008:
                        k = clean_k
                        break
                ox = rb[0] if as_outer else (rb[0] - ma * k)
                oy = rb[1] if as_outer else (rb[1] - mc * k)
                inner_exp = (ox + ma * k, oy + mc * k, ox + (pw - mc) * k, oy + (ph - mc) * k)
                outer_exp = (ox, oy, ox + pw * k, oy + ph * k)
                tol = max(1.5, 0.015 * max(pw, ph) * k)
                mtol = max(1.5, 0.05 * mc * k)

                score = 0.0
                has_outer = any(
                    abs(r[0] - outer_exp[0]) <= tol and abs(r[1] - outer_exp[1]) <= tol
                    and abs(r[2] - outer_exp[2]) <= tol and abs(r[3] - outer_exp[3]) <= tol
                    for r in rects
                )
                has_inner = any(
                    abs(r[0] - inner_exp[0]) <= mtol and abs(r[1] - inner_exp[1]) <= mtol
                    and abs(r[2] - inner_exp[2]) <= mtol and abs(r[3] - inner_exp[3]) <= mtol
                    for r in rects
                )
                if has_outer and has_inner:
                    score += 4.5
                elif has_outer or has_inner:
                    score += 1.5

                # Title block at bottom-right of inner border: 180*k x (56*k or 32*k)
                tb_w_exp = 180.0 * k
                tb_hs_exp = (32.0 * k, 56.0 * k) if pname in ("A4", "A4V") else (56.0 * k,)
                has_tb = any(
                    abs(r[2] - inner_exp[2]) <= mtol
                    and abs(r[1] - inner_exp[1]) <= mtol
                    and abs((r[2] - r[0]) - tb_w_exp) <= max(3.0, 0.08 * tb_w_exp)
                    and any(abs((r[3] - r[1]) - th_e) <= max(3.0, 0.12 * th_e) for th_e in tb_hs_exp)
                    for r in rects
                )
                if has_tb:
                    score += 4.5
                if med_h is not None and 2.1 <= (med_h / k) <= 5.6:
                    score += 2.0
                if expected_paper and expected_paper == pname:
                    score += 3.0
                if abs(k - 1.0) <= 0.01:
                    score += 0.5

                cand = {
                    "paper": pname,
                    "scale": round(k, 6),
                    "origin": [round(ox, 4), round(oy, 4)],
                    "has_outer": has_outer,
                    "has_inner": has_inner,
                    "has_titleblock": has_tb,
                    "score": round(score, 2),
                }
                if best is None or score > best[0]:
                    best = (score, cand)

    if best is None or best[0] < 6.0:
        return None
    info = best[1]
    if abs(info["scale"] - 1.0) <= 0.008 and abs(info["origin"][0]) <= 0.5 and abs(info["origin"][1]) <= 0.5:
        return None
    return info


# ---------------------------------------------------------------------------
# Public Normalization Entry Points
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class NormalizedDXF:
    tables: dict[str, Any]
    entities: list[dict[str, Any]]
    blocks: dict[str, list[dict[str, Any]]]
    normalized: bool
    space_mode: str  # "model_1to1" | "model_scaled_frame" | "paper_space_viewports" | "paper_space_only"
    frame_scale: float
    coord_offset: tuple[float, float]
    detected_paper: str | None
    viewports: tuple[dict[str, Any], ...]
    inserts_expanded: int
    max_insert_depth: int
    entity_count_in: int
    entity_count_out: int
    layout_name: str | None = None
    cycles: int = 0

    def checked(self):
        if self.cycles:
            raise NormalizationError(f"CYCLIC_INSERT: {self.cycles} recursive block references")
        return self

    def summary(self) -> dict[str, Any]:
        return {
            "normalized": self.normalized,
            "layout_name": self.layout_name,
            "cycles": self.cycles,
            "space_mode": self.space_mode,
            "frame_scale": self.frame_scale,
            "coord_offset": list(self.coord_offset),
            "detected_paper": self.detected_paper,
            "viewports": [
                {k: v for k, v in vp.items() if k not in ("matrix", "clip")}
                for vp in self.viewports
            ],
            "inserts_expanded": self.inserts_expanded,
            "max_insert_depth": self.max_insert_depth,
            "entity_count_in": self.entity_count_in,
            "entity_count_out": self.entity_count_out,
        }


def needs_normalization(
    entities: list[dict[str, Any]],
    blocks: dict[str, list[dict[str, Any]]] | None = None,
    *,
    expand_all_inserts: bool = False,
    block_bases=None,
    expected_paper: str | None = None,
) -> dict[str, bool]:
    bmap = blocks or {}
    ps_ents = [e for e in entities if not _flag(e.get("tags", ()), 60) and _flag(e.get("tags", ()), 67)]
    ms_ents = [e for e in entities if not _flag(e.get("tags", ()), 60) and not _flag(e.get("tags", ()), 67)]
    vps = _parse_viewports(ps_ents) if ps_ents else []
    has_ps_vp = bool(vps)
    has_ps_only = bool(ps_ents) and not ms_ents and not vps
    if expand_all_inserts:
        has_ins = any(e.get("kind") == "INSERT" for e in entities if not _flag(e.get("tags", ()), 60))
    else:
        has_ins = any(
            e.get("kind") == "INSERT" and _needs_expansion(e, bmap, block_bases)
            for e in entities if not _flag(e.get("tags", ()), 60)
        )
    has_scaled = False if (has_ps_vp or has_ps_only) else (_detect_scaled_or_shifted_frame(ms_ents, expected_paper=expected_paper) is not None)
    return {
        "has_paperspace_vp": has_ps_vp,
        "has_paperspace_only": has_ps_only,
        "has_expandable_insert": has_ins,
        "has_scaled_or_shifted_frame": has_scaled,
    }


def normalize_parsed(
    tables: dict[str, Any],
    entities: list[dict[str, Any]],
    blocks: dict[str, list[dict[str, Any]]] | None = None,
    *,
    block_bases: dict[str, tuple[float, float]] | None = None,
    expand_inserts: bool = True,
    expand_all_inserts: bool = False,
    layout_name: str | None = None,
    normalize_paperspace: bool = True,
    normalize_scaled_frame: bool = True,
    force: bool = False,
    expected_paper: str | None = None,
) -> NormalizedDXF:
    """Normalize parsed DXF records into unified 1:1 paper-mm Model Space entities."""
    bsrc = blocks or {}
    bbases = block_bases or {}
    ent_in = len(entities)

    selected = None
    if normalize_paperspace:
        entities, selected = _select_layout(entities, layout_name)
    flags = needs_normalization(
        entities,
        bsrc,
        expand_all_inserts=expand_all_inserts or force,
        block_bases=bbases,
        expected_paper=expected_paper,
    )
    do_ps = normalize_paperspace and (flags["has_paperspace_vp"] or flags["has_paperspace_only"] or layout_name is not None)
    do_ins = expand_inserts and (flags["has_expandable_insert"] or force)
    do_scale = normalize_scaled_frame and (not do_ps) and flags["has_scaled_or_shifted_frame"]

    if not (do_ps or do_ins or do_scale):
        return NormalizedDXF(
            tables=tables,
            entities=entities,
            blocks=bsrc,
            normalized=False,
            space_mode="model_1to1",
            frame_scale=1.0,
            coord_offset=(0.0, 0.0),
            detected_paper=None,
            viewports=(),
            inserts_expanded=0,
            max_insert_depth=0,
            entity_count_in=ent_in,
            entity_count_out=ent_in,
        )

    bdst: dict[str, list[dict[str, Any]]] = dict(bsrc)
    ins_stats: dict[str, int] = {"inserts_expanded": 0, "max_insert_depth": 0}
    pred = None
    if not (expand_all_inserts or force or do_ps or do_scale):
        def pred(entity, blocks):
            return _needs_expansion(entity, blocks, bbases)

    if do_ps:
        ps_raw = [e for e in entities if not _flag(e.get("tags", ()), 60) and _flag(e.get("tags", ()), 67)]
        ms_raw = [e for e in entities if not _flag(e.get("tags", ()), 60) and not _flag(e.get("tags", ()), 67)]
        vps = _parse_viewports(ps_raw)
        ps_non_vp = [e for e in ps_raw if e.get("kind") != "VIEWPORT"]

        # Expand Paper Space entities (clear 67->0)
        out_ents = _expand_entity_list(
            ps_non_vp,
            bsrc,
            bdst,
            bbases,
            clear_paperspace=True,
            expand_predicate=pred if expand_inserts else (lambda *_: False),
            stats=ins_stats,
        )

        # Expand Model Space once, then project & clip through every active VIEWPORT
        if vps and ms_raw:
            ms_exp = _expand_entity_list(
                ms_raw,
                bsrc,
                bdst,
                bbases,
                clear_paperspace=True,
                expand_predicate=pred if expand_inserts else (lambda *_: False),
                stats=ins_stats,
            )
            vp_records: list[dict[str, Any]] = []
            for vp in vps:
                m_vp = vp["matrix"]
                clip = vp["clip"]
                vp_cnt = 0
                for me in ms_exp:
                    te = transform_entity(
                        me,
                        m_vp,
                        blocks_src=bdst,
                        blocks_dst=bdst,
                        handle_prefix=f"VP{vp['id']}/",
                        clear_paperspace=True,
                    )
                    if te is None:
                        raise NormalizationError(f"INVALID_TRANSFORM: {me['kind']}")
                    for piece in _viewport_pieces(te, clip):
                        if len(out_ents) >= _MAX_EXPANDED_ENTITIES:
                            raise NormalizationError("ENTITY_LIMIT: viewport output budget exhausted")
                        out_ents.append(piece)
                        vp_cnt += 1
                rec = dict(vp)
                rec["entity_count"] = vp_cnt
                vp_records.append(rec)
            space_mode = "paper_space_viewports"
        else:
            vp_records = []
            space_mode = "paper_space_only"

        # Check if Paper Space itself had a non-zero origin or scale (rare, usually 1:1 at 0,0)
        frame_info = _detect_scaled_or_shifted_frame(out_ents, expected_paper=expected_paper) if normalize_scaled_frame else None
        scale_out = 1.0
        off_out = (0.0, 0.0)
        det_paper = None
        if frame_info is not None:
            scale_out = frame_info["scale"]
            off_out = (frame_info["origin"][0], frame_info["origin"][1])
            det_paper = frame_info["paper"]
            m_fix = mat_mul(mat_scale(1.0 / scale_out, 1.0 / scale_out), mat_translate(-off_out[0], -off_out[1]))
            out_ents = [
                te for e in out_ents
                if (te := transform_entity(e, m_fix, blocks_src=bdst, blocks_dst=bdst, clear_paperspace=True)) is not None
            ]
        return NormalizedDXF(
            tables=tables,
            entities=out_ents,
            blocks=bdst,
            normalized=True,
            space_mode=space_mode,
            frame_scale=scale_out,
            coord_offset=off_out,
            detected_paper=det_paper,
            viewports=tuple(vp_records),
            inserts_expanded=ins_stats["inserts_expanded"],
            cycles=ins_stats.get("cycles", 0),
            max_insert_depth=ins_stats["max_insert_depth"],
            entity_count_in=ent_in,
            entity_count_out=len(out_ents),
            layout_name=selected,
        )

    # Model Space path: expand INSERTs first, then normalize enlarged/shifted frame if detected
    ms_vis = [e for e in entities if not _flag(e.get("tags", ()), 60) and not _flag(e.get("tags", ()), 67)]
    expanded = (
        _expand_entity_list(
            ms_vis,
            bsrc,
            bdst,
            bbases,
            clear_paperspace=False,
            expand_predicate=pred,
            stats=ins_stats,
        )
        if do_ins
        else list(ms_vis)
    )

    frame_info = _detect_scaled_or_shifted_frame(expanded, expected_paper=expected_paper) if normalize_scaled_frame else None
    if frame_info is not None:
        k = frame_info["scale"]
        ox, oy = frame_info["origin"]
        m_norm = mat_mul(mat_scale(1.0 / k, 1.0 / k), mat_translate(-ox, -oy))
        norm_ents = [
            te for e in expanded
            if (te := transform_entity(e, m_norm, blocks_src=bdst, blocks_dst=bdst)) is not None
        ]
        return NormalizedDXF(
            tables=tables,
            entities=norm_ents,
            blocks=bdst,
            normalized=True,
            space_mode="model_scaled_frame",
            frame_scale=k,
            coord_offset=(ox, oy),
            detected_paper=frame_info["paper"],
            viewports=(),
            inserts_expanded=ins_stats["inserts_expanded"],
            cycles=ins_stats.get("cycles", 0),
            max_insert_depth=ins_stats["max_insert_depth"],
            entity_count_in=ent_in,
            entity_count_out=len(norm_ents),
        )

    return NormalizedDXF(
        tables=tables,
        entities=expanded,
        blocks=bdst,
        normalized=ins_stats["inserts_expanded"] > 0,
        space_mode="model_1to1",
        frame_scale=1.0,
        coord_offset=(0.0, 0.0),
        detected_paper=None,
        viewports=(),
        inserts_expanded=ins_stats["inserts_expanded"],
        cycles=ins_stats.get("cycles", 0),
        max_insert_depth=ins_stats["max_insert_depth"],
        entity_count_in=ent_in,
        entity_count_out=len(expanded),
    )


def normalize_dxf(
    path: Path | str,
    *,
    parsed_blocks=None,
    expand_inserts: bool = True,
    expand_all_inserts: bool = False,
    layout_name: str | None = None,
    normalize_paperspace: bool = True,
    normalize_scaled_frame: bool = True,
    force: bool = False,
    expected_paper: str | None = None,
) -> NormalizedDXF:
    """Read and structurally normalize a DXF file to 1:1 paper mm coordinates."""
    path = Path(path)
    (tables, entities), blocks = with_blocks(path) if parsed_blocks is None else parsed_blocks
    bbases = read_block_bases(path) if path.is_file() else {}
    return normalize_parsed(
        tables,
        entities,
        blocks,
        block_bases=bbases,
        expand_inserts=expand_inserts,
        expand_all_inserts=expand_all_inserts,
        layout_name=layout_name,
        normalize_paperspace=normalize_paperspace,
        normalize_scaled_frame=normalize_scaled_frame,
        force=force,
        expected_paper=expected_paper,
    )


def prepare_dxf(path, *, layout_name=None):
    """Shared, fully expanded geometry for the standalone probes."""
    return normalize_dxf(path, expand_all_inserts=True, layout_name=layout_name).checked()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("dxf", type=Path, help="Input DXF file to inspect/normalize")
    ap.add_argument("--layout-name")
    ap.add_argument("--expected-paper", choices=sorted(_ISO_PAPERS), default=None, help="Optional paper size hint")
    ap.add_argument("--expand-all-inserts", action="store_true", help="Expand all INSERT blocks including unrotated unit blocks")
    ap.add_argument("--out", type=Path, default=None, help="Optional JSON summary output path")
    args = ap.parse_args(argv)
    try:
        res = normalize_dxf(
            args.dxf,
            expand_all_inserts=args.expand_all_inserts,
            expected_paper=args.expected_paper, layout_name=args.layout_name,
        ).checked()
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"status": "ERROR", "file": args.dxf.name, "reason": str(exc)}, ensure_ascii=False, indent=2))
        return 1
    payload = {"status": "OK", "file": args.dxf.name, **res.summary()}
    text = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
