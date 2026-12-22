"""Instance-grouped BOM generation and validation."""

import math

_ROW_KEYS = frozenset({"path", "definition", "name", "volume"})
_BOM_KEYS = frozenset({"item", "definition", "name", "quantity", "paths"})
_VOL_ABS_TOL = 0.001
_VOL_REL_TOL = 1e-7


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _req_str(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a nonempty string")
    return value


def _req_vol(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("volume must be a positive finite number")
    if not math.isfinite(value) or value <= 0:
        raise ValueError("volume must be a positive finite number")
    return value


def bom(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("rows must be a nonempty list")
    seen_paths, groups = set(), {}
    for row in rows:
        if not isinstance(row, dict) or row.keys() != _ROW_KEYS:
            raise ValueError("row must have exact keys path, definition, name, volume")
        path = _req_str(row["path"], "path")
        if path in seen_paths:
            raise ValueError(f"duplicate path: {path!r}")
        seen_paths.add(path)
        defn = _req_str(row["definition"], "definition")
        name = _req_str(row["name"], "name")
        vol = _req_vol(row["volume"])
        grp = groups.get(defn)
        if grp is None:
            groups[defn] = [name, vol, vol, [path]]
        else:
            if grp[0] != name:
                raise ValueError(f"inconsistent name for definition {defn!r}")
            lo, hi = min(grp[1], vol), max(grp[2], vol)
            if not math.isclose(lo, hi, rel_tol=_VOL_REL_TOL, abs_tol=_VOL_ABS_TOL):
                raise ValueError(f"inconsistent volume for definition {defn!r}")
            grp[1], grp[2] = lo, hi
            grp[3].append(path)
    return [
        {"item": i, "definition": d, "name": g[0], "quantity": len(g[3]), "paths": g[3]}
        for i, (d, g) in enumerate(groups.items(), 1)
    ]


def check(rows, table, leaders):
    expected = bom(rows)
    if not isinstance(table, list) or len(table) != len(expected):
        raise ValueError("table does not match expected BOM")
    for entry, exp in zip(table, expected):
        if not isinstance(entry, dict) or entry.keys() != _BOM_KEYS:
            raise ValueError("malformed BOM table entry")
        paths = entry["paths"]
        if (
            not _is_int(entry["item"]) or not _is_int(entry["quantity"])
            or not isinstance(entry["definition"], str) or not isinstance(entry["name"], str)
            or not isinstance(paths, list) or not all(isinstance(p, str) for p in paths)
            or entry != exp
        ):
            raise ValueError("table does not exactly match BOM")
    if not isinstance(leaders, list) or len(leaders) != len(expected):
        raise ValueError("leaders must have exactly one entry per BOM item")
    item_paths = {g["item"]: set(g["paths"]) for g in expected}
    seen_items = set()
    for pair in leaders:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError("each leader must be an [item, path] pair")
        item, path = pair
        if not _is_int(item) or item not in item_paths or item in seen_items:
            raise ValueError("invalid or duplicate leader item")
        if not isinstance(path, str) or path not in item_paths[item]:
            raise ValueError("leader path does not belong to item definition")
        seen_items.add(item)
    return True
