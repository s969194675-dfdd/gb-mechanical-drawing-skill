"""Analytic outline construction without CAD or COM dependencies."""
import math


def line_circle_y(cx: float, cy: float, r: float, x: float, upper: bool = True) -> float:
    """Exact analytic Y intersection of vertical line X=x with circle (cx, cy, r).
    Eliminates hardcoded coordinates & protruding contour stubs (Rule L5).
    """
    dx = x - cx
    if abs(dx) > r:
        raise ValueError(f"Vertical line x={x} does not intersect circle ({cx},{cy},r={r})")
    dy = math.sqrt(max(0.0, r * r - dx * dx))
    return cy + dy if upper else cy - dy


def tangent_to_circle(ext_pt, center, r: float, side: str = "right"):
    """Exact analytic tangent point on circle (center, r) from external point ext_pt.
    side='right' chooses the tangent point with larger X (or larger Y if vertical); 'left' chooses smaller.
    """
    px, py = ext_pt
    cx, cy = center
    dx, dy = px - cx, py - cy
    d2 = dx * dx + dy * dy
    if d2 <= r * r:
        raise ValueError(f"Point {ext_pt} is inside or on circle ({center}, r={r})")
    d = math.sqrt(d2)
    base_ang = math.atan2(dy, dx)
    alpha = math.acos(r / d)
    t1 = (cx + r * math.cos(base_ang + alpha), cy + r * math.sin(base_ang + alpha))
    t2 = (cx + r * math.cos(base_ang - alpha), cy + r * math.sin(base_ang - alpha))
    if side == "right":
        return t1 if t1[0] >= t2[0] else t2
    elif side == "left":
        return t1 if t1[0] <= t2[0] else t2
    elif side == "top":
        return t1 if t1[1] >= t2[1] else t2
    return t1 if t1[1] <= t2[1] else t2
