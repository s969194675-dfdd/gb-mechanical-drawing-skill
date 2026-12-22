"""Classify verified coaxial bore intervals into independent bore groups."""

from _common import finite as _num

TOL = 1e-5





def _parse_row(row):
    if not isinstance(row, (list, tuple)) or len(row) != 5:
        raise ValueError("row must have 5 items: [lo, hi, radius, low_blocked, high_blocked]")
    lo, hi, r = _num(row[0], "lo"), _num(row[1], "hi"), _num(row[2], "radius")
    lb, hb = row[3], row[4]
    if not (lo < hi) or not (r > 0.0):
        raise ValueError("require lo < hi and radius > 0")
    if type(lb) is not bool or type(hb) is not bool:
        raise ValueError("blocked flags must be exact bool")
    return (lo, hi, r, lb, hb)


def _group_dict(stages, low_blocked, high_blocked):
    open_ends = [e for e, b in (("low", low_blocked), ("high", high_blocked)) if not b]
    base = ("closed", "blind", "through")[len(open_ends)]
    kind = f"stepped_{base}" if len(stages) > 1 else base
    return {"kind": kind, "stages": stages, "open": open_ends}


def classify(rows):
    if isinstance(rows, (str, bytes, bytearray)):
        raise ValueError("rows must be a sequence of intervals")
    try:
        it = iter(rows)
    except TypeError as exc:
        raise ValueError("rows must be iterable") from exc
    parsed = [_parse_row(row) for row in it]
    if not parsed:
        return []
    parsed.sort(key=lambda item: (item[0], item[1]))
    groups = []
    prev_lo, prev_hi, r0, low_blk, high_blk = parsed[0]
    stages = [[prev_lo, prev_hi, r0]]
    for lo, hi, r, lb, hb in parsed[1:]:
        if prev_hi - lo > TOL or lo <= prev_lo or hi <= prev_hi:
            raise ValueError("overlapping bore intervals")
        if lo - prev_hi > TOL:
            groups.append(_group_dict(stages, low_blk, high_blk))
            stages, low_blk, high_blk = [[lo, hi, r]], lb, hb
        else:
            if high_blk or lb:
                raise ValueError("impossible adjacency with blocked inside face")
            if abs(r - stages[-1][2]) <= TOL:
                stages[-1][1] = hi
            else:
                stages.append([lo, hi, r])
            high_blk = hb
        prev_lo, prev_hi = lo, hi
    groups.append(_group_dict(stages, low_blk, high_blk))
    return groups
