"""Fit aligned first-angle views to the reserved assembly sheet area."""

import math
from numbers import Real

SCALES = (1, 0.5, 0.4, 0.25, 0.2, 0.1, 0.05)
PAPERS = (("A1", 841.0, 594.0), ("A0", 1189.0, 841.0))
LEFT, RIGHT, BOTTOM, TOP, GAP = 65.0, 230.0, 68.0, 55.0, 65.0


def _pos_finite(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError("Dimensions must be positive finite numbers.")
    try:
        num = float(value)
    except OverflowError as exc:
        raise ValueError("Dimensions must be positive finite numbers.") from exc
    if not math.isfinite(num) or num <= 0.0:
        raise ValueError("Dimensions must be positive finite numbers.")
    return num


def fit(width: float, depth: float, height: float) -> dict:
    """Fit first-angle FRONT+TOP or FRONT+LEFT orthographic views onto A1/A0."""
    w, d, h = _pos_finite(width), _pos_finite(depth), _pos_finite(height)
    for k in SCALES:
        sw, sd, sh = w * k, d * k, h * k
        for paper, pw, ph in PAPERS:
            aw, ah = pw - RIGHT - LEFT, ph - TOP - BOTTOM
            best = None
            ft_w, ft_h = sw, sd + GAP + sh
            if ft_w <= aw and ft_h <= ah:
                ox, oy = LEFT + (aw - ft_w) / 2.0, BOTTOM + (ah - ft_h) / 2.0
                fy0 = oy + sd + GAP
                best = (
                    sw * (sh + sd),
                    {"F": [ox, fy0, ox + sw, fy0 + sh], "T": [ox, oy, ox + sw, oy + sd]},
                )
            fl_w, fl_h = sw + GAP + sd, sh
            if fl_w <= aw and fl_h <= ah:
                area = (sw + sd) * sh
                if best is None or area > best[0]:
                    ox, oy = LEFT + (aw - fl_w) / 2.0, BOTTOM + (ah - fl_h) / 2.0
                    lx0 = ox + sw + GAP
                    best = (
                        area,
                        {"F": [ox, oy, ox + sw, oy + sh], "L": [lx0, oy, lx0 + sd, oy + sh]},
                    )
            if best is not None:
                return {"paper": paper, "k": k, "views": best[1]}
    raise ValueError("Model does not fit on A1 or A0 at any supported scale.")
