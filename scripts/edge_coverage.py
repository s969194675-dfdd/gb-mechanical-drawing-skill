"""Bidirectional line-coverage comparison for 2D curves in paper millimeters."""

import math
from typing import Any

from _common import finite

from shapely import LineString, line_merge, unary_union


PT = 72 / 25.4


def _clip(lines, window):
    out = []
    def add(g):
        if g.is_empty:
            return
        if g.geom_type == "LineString" and g.length > 0:
            out.append(g)
        elif hasattr(g, "geoms"):
            for child in g.geoms:
                add(child)
    for line in lines:
        add(line.intersection(window))
    return out


def ink_check(page, lines, window):
    """Find white masks even when contour paths remain present in PDF content."""
    import fitz
    import numpy as np

    x, y, X, Y = window.bounds
    rect = fitz.Rect(x*PT, page.rect.height-Y*PT, X*PT, page.rect.height-y*PT)
    dpi = 360
    pix = page.get_pixmap(dpi=dpi, clip=rect, colorspace=fitz.csGRAY, annots=False)
    raster = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
    count = missed = 0
    first = None
    for line in lines:
        n = max(1, math.ceil(line.length / .10))
        for j in range(n+1):
            pt = line.interpolate(j/n, normalized=True)
            u = math.floor(pt.x * dpi / 25.4) - pix.x
            v = math.floor((page.rect.height - pt.y * PT) * dpi / 72) - pix.y
            count += 1
            if not (1 <= u < pix.width-1 and 1 <= v < pix.height-1
                    and raster[v-1:v+2, u-1:u+2].min() < 100):
                missed += 1
                first = first or [round(pt.x, 3), round(pt.y, 3)]
    return dict(samples=count, missed=missed, first_mm=first)


def _r(value: float) -> float:
    return round(float(value), 5) + 0.0


def _pos_float(val: object, name: str) -> float:
    value = finite(val, name)
    if value <= 0:
        raise ValueError(f"{name} must be positive")
    return value


def _validate_lines(lines: object, name: str, *, allow_empty: bool) -> list[LineString]:
    if not isinstance(lines, list) or (not allow_empty and not lines):
        raise ValueError(f"{name} must be a {'list' if allow_empty else 'non-empty list'} of LineStrings")
    for g in lines:
        if type(g) is not LineString or g.is_empty or len(g.coords[0]) != 2:
            raise ValueError(f"{name} elements must be non-empty LineStrings")
        if not all(math.isfinite(v) for pt in g.coords for v in pt):
            raise ValueError(f"{name} contains nonfinite coordinates")
        if not g.is_valid or not math.isfinite(g.length) or g.length <= 0.0:
            raise ValueError(f"{name} contains an invalid or zero-length LineString")
    return lines


def _iter_lines(geom: Any) -> list[LineString]:
    if geom.is_empty:
        return []
    if isinstance(geom, LineString):
        return [geom]
    return [line for part in getattr(geom, "geoms", ()) for line in _iter_lines(part)]


def _uncovered(source: Any, support: Any, tol: float, min_gap: float) -> list[dict[str, Any]]:
    """Return merged uncovered fragments of source outside buffered support."""
    if source.is_empty:
        return []
    diff = source if support.is_empty else source.difference(support.buffer(tol, cap_style="round"))
    merged = line_merge(diff) if not diff.is_empty else diff
    findings = [
        {
            "length_mm": _r(seg.length),
            "start": [_r(seg.coords[0][0]), _r(seg.coords[0][1])],
            "end": [_r(seg.coords[-1][0]), _r(seg.coords[-1][1])],
            "bounds": [_r(b) for b in seg.bounds],
        }
        for seg in _iter_lines(merged)
        if seg.length >= min_gap
    ]
    findings.sort(key=lambda item: (-item["length_mm"], item["bounds"]))
    return findings


def compare(
    expected: list[LineString], actual: list[LineString], *, tolerance: float, min_gap: float
) -> dict[str, Any]:
    """Compare expected and actual LineString coverage in paper mm."""
    tol, gap = _pos_float(tolerance, "tolerance"), _pos_float(min_gap, "min_gap")
    exp_lines = _validate_lines(expected, "expected", allow_empty=False)
    act_lines = _validate_lines(actual, "actual", allow_empty=True)
    exp_union = unary_union(exp_lines)
    act_union = unary_union(act_lines) if act_lines else LineString()
    missing = _uncovered(exp_union, act_union, tol, gap)
    extra = _uncovered(act_union, exp_union, tol, gap)
    return {
        "ok": bool(act_lines) and not missing and not extra,
        "missing": missing,
        "extra": extra,
        "expected_mm": _r(exp_union.length),
        "actual_mm": _r(act_union.length),
    }
