"""Validate and classify section edges on revolved parts."""

from _common import finite

_BAD_SEQ = (str, bytes, bytearray, dict, set, frozenset)


def _num(v, name):
    return finite(v, name, wrong_type=TypeError, preserve=True)


def revolved_edges(features, view_dir="left"):
    """Orthographic end-view edges for a coaxial stepped solid.
    Material at x is (max_bore, max_outer); returns (r, kind, vis)
    in first-seen radius order. Limits: sharp coaxial steps only
    (no tapers, fillets, chamfers, or off-axis features).
    """
    if not isinstance(view_dir, str) or view_dir not in ("left", "right"):
        raise ValueError("view_dir must be 'left' or 'right'")
    if isinstance(features, _BAD_SEQ):
        raise TypeError("features must be a nonempty sequence")
    try:
        items = list(features)
    except TypeError as exc:
        raise TypeError("features must be a nonempty sequence") from exc
    if not items:
        raise ValueError("features must be nonempty")
    parsed = []
    for item in items:
        if isinstance(item, _BAD_SEQ):
            raise TypeError("feature must be a 4-item sequence")
        try:
            r, x0, x1, kind = item
        except (TypeError, ValueError) as exc:
            raise ValueError("feature must be (radius, x0, x1, kind)") from exc
        r, x0, x1 = _num(r, "radius"), _num(x0, "x0"), _num(x1, "x1")
        if r <= 0 or not (x0 < x1):
            raise ValueError("require radius > 0 and x0 < x1")
        if not isinstance(kind, str) or kind not in ("outer", "bore"):
            raise ValueError("kind must be 'outer' or 'bore'")
        parsed.append((r, x0, x1, kind))
    if not any(kind == "outer" for _, _, _, kind in parsed):
        raise ValueError("at least one 'outer' feature is required")
    xs = sorted({x for _, x0, x1, _ in parsed for x in (x0, x1)})
    idx = {x: i for i, x in enumerate(xs)}
    max_out, max_bore = [0] * (len(xs) - 1), [0] * (len(xs) - 1)
    for r, x0, x1, kind in parsed:
        arr = max_out if kind == "outer" else max_bore
        for i in range(idx[x0], idx[x1]):
            arr[i] = max(arr[i], r)
    if not any(o > b for o, b in zip(max_out, max_bore)):
        raise ValueError("final solid is empty")
    slabs = list(zip(max_out, max_bore))
    if view_dir == "right":
        slabs.reverse()
    edges = []
    for r in dict.fromkeys(r for r, _, _, _ in parsed):
        inside = [b < r <= o for o, b in slabs]
        outside = [b <= r < o for o, b in slabs]
        if inside == outside:
            continue
        i_in = inside.index(True) if any(inside) else -1
        i_out = outside.index(True) if any(outside) else -1
        vis = "visible" if i_in != i_out else "hidden"
        k = next(i for i, (a, b) in enumerate(zip(inside, outside)) if a != b)
        edges.append((r, "outer" if inside[k] else "bore", vis))
    return edges
