"""Deterministic geometry generator for automatic drawing annotation placement."""

from _common import finite, read_json as _read_json
import math
from shapely.geometry import LineString, Point, box

_EPS = 1e-12
_OVERSHOOT = 2.0
_SHELF_PAD = 4.0
_ANGLES_DEG = (45.0, 32.0, 56.0, 38.0, 51.0, 30.5, 59.5, 41.5, 48.5, 27.0, 62.5, 35.0)


def _num(v,name):
    return finite(v,name) + 0.0


def _pos(value, name):
    out = _num(value, name)
    if out <= 0.0:
        raise ValueError(f"{name} must be positive")
    return out


def _bool(value, name):
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a bool")
    return value


def _side(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value not in (-1, 1):
        raise ValueError(f"{name} must be -1 or 1")
    return value


def _view_index(value, count, name):
    if isinstance(value, bool) or not isinstance(value, int) or not (0 <= value < count):
        raise ValueError(f"{name} must be a valid zero-based view index")
    return value


def _pair(value, name):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError(f"{name} must be a 2-element sequence")
    return _num(value[0], f"{name}[0]"), _num(value[1], f"{name}[1]")


def _unique_id(value, seen, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")
    if value in seen:
        raise ValueError(f"duplicate id: {value!r}")
    seen.add(value)
    return value


def _require_dict(item, keys, name):
    if not isinstance(item, dict):
        raise ValueError(f"{name} must be a dict")
    for key in keys:
        if key not in item:
            raise ValueError(f"{name} missing required key {key!r}")


def expand(views, dims, holes, *, offsets=(9, 17, 25, 33), gap=0.8):
    """Expand view, dimension, and hole specs into placement requests and callouts."""
    gap_val = _num(gap, "gap")
    if gap_val < 0.0:
        raise ValueError("gap must be non-negative")

    if not isinstance(offsets, (list, tuple)) or not offsets:
        raise ValueError("offsets must be a nonempty sequence")
    offset_vals = [_pos(v, f"offsets[{i}]") for i, v in enumerate(offsets)]

    if not isinstance(views, (list, tuple)) or not views:
        raise ValueError("views must be a nonempty sequence")
    parsed_views = []
    view_boxes = []
    for i, view in enumerate(views):
        if not isinstance(view, (list, tuple)) or len(view) != 4:
            raise ValueError(f"views[{i}] must be [left, bottom, right, top]")
        left = _num(view[0], f"views[{i}][0]")
        bottom = _num(view[1], f"views[{i}][1]")
        right = _num(view[2], f"views[{i}][2]")
        top = _num(view[3], f"views[{i}][3]")
        if right <= left or top <= bottom:
            raise ValueError(f"views[{i}] must have positive width and height")
        parsed_views.append((left, bottom, right, top))
        view_boxes.append(box(left, bottom, right, top))

    if not isinstance(dims, (list, tuple)):
        raise ValueError("dims must be a list or tuple")
    if not isinstance(holes, (list, tuple)):
        raise ValueError("holes must be a list or tuple")

    seen_ids = set()
    parsed_dims = []
    for i, dim in enumerate(dims):
        name = f"dims[{i}]"
        _require_dict(dim, ("id", "view", "a", "b", "vertical", "text_size", "side"), name)
        dim_id = _unique_id(dim["id"], seen_ids, f"{name}.id")
        v_idx = _view_index(dim["view"], len(parsed_views), f"{name}.view")
        left, bottom, right, top = parsed_views[v_idx]
        ax, ay = _pair(dim["a"], f"{name}.a")
        bx, by = _pair(dim["b"], f"{name}.b")
        if not (left <= ax <= right and bottom <= ay <= top):
            raise ValueError(f"{name}.a must lie inside selected view")
        if not (left <= bx <= right and bottom <= by <= top):
            raise ValueError(f"{name}.b must lie inside selected view")
        vertical = _bool(dim["vertical"], f"{name}.vertical")
        ts = dim["text_size"]
        if not isinstance(ts, (list, tuple)) or len(ts) != 2:
            raise ValueError(f"{name}.text_size must be [width, height]")
        tw = _pos(ts[0], f"{name}.text_size[0]")
        th = _pos(ts[1], f"{name}.text_size[1]")
        side = _side(dim["side"], f"{name}.side")
        flip = _bool(dim["flip"], f"{name}.flip") if "flip" in dim else False
        parsed_dims.append((dim_id, v_idx, ax, ay, bx, by, vertical, tw, th, side, flip))

    parsed_holes = []
    for i, hole in enumerate(holes):
        name = f"holes[{i}]"
        _require_dict(
            hole,
            ("id", "view", "center", "radius", "text", "text_width", "side"),
            name,
        )
        hole_id = _unique_id(hole["id"], seen_ids, f"{name}.id")
        v_idx = _view_index(hole["view"], len(parsed_views), f"{name}.view")
        left, bottom, right, top = parsed_views[v_idx]
        cx, cy = _pair(hole["center"], f"{name}.center")
        radius = _pos(hole["radius"], f"{name}.radius")
        if (
            cx - radius < left - _EPS
            or cx + radius > right + _EPS
            or cy - radius < bottom - _EPS
            or cy + radius > top + _EPS
        ):
            raise ValueError(f"{name} circle must lie fully inside selected view")
        text = hole["text"]
        if not isinstance(text, str) or not text.strip() or chr(10) in text or chr(13) in text:
            raise ValueError(f"{name}.text must be a string")
        text_width = _pos(hole["text_width"], f"{name}.text_width")
        side = _side(hole["side"], f"{name}.side")
        parsed_holes.append((hole_id, v_idx, cx, cy, radius, text, text_width, side, Point(cx, cy)))

    requests = []
    for dim_id, v_idx, ax, ay, bx, by, vertical, tw, th, side, flip in parsed_dims:
        left, bottom, right, top = parsed_views[v_idx]
        other_boxes = [vb for j, vb in enumerate(view_boxes) if j != v_idx]
        sides = (side, -side) if flip else (side,)
        rails = []
        seen_rails = set()
        for s in sides:
            edge = (left if s < 0 else right) if vertical else (bottom if s < 0 else top)
            for off in offset_vals:
                rail = edge + s * off
                if rail in seen_rails:
                    continue
                seen_rails.add(rail)
                end = rail + s * _OVERSHOOT
                if vertical:
                    seg_a = LineString([(ax, ay), (end, ay)])
                    seg_b = LineString([(bx, by), (end, by)])
                else:
                    seg_a = LineString([(ax, ay), (ax, end)])
                    seg_b = LineString([(bx, by), (bx, end)])
                if any(
                    seg_a.distance(ob) <= gap_val or seg_b.distance(ob) <= gap_val
                    for ob in other_boxes
                ):
                    continue
                rails.append(rail)
        if not rails:
            raise ValueError(f"no valid rails remaining for dim {dim_id!r}")
        requests.append(
            {
                "id": dim_id,
                "a": [ax, ay],
                "b": [bx, by],
                "vertical": vertical,
                "text_size": [tw, th],
                "rails": rails,
            }
        )

    hole_offsets = sorted(set(offset_vals))[:14]
    angle_count = max(1, min(len(_ANGLES_DEG), 12 // len(hole_offsets)))
    angles_rad = [math.radians(deg) for deg in _ANGLES_DEG[:angle_count]]
    hole_clearance = gap_val + 1.0

    callouts = []
    for idx, (hole_id, v_idx, cx, cy, radius, text, text_width, side, _center_pt) in enumerate(
        parsed_holes
    ):
        left, bottom, right, top = parsed_views[v_idx]
        other_boxes = [vb for j, vb in enumerate(view_boxes) if j != v_idx]
        other_holes = [
            (h[8], h[4] + hole_clearance) for j, h in enumerate(parsed_holes) if j != idx
        ]
        sign_ys = (1, -1) if cy >= 0.5 * (bottom + top) else (-1, 1)
        shelf_len = text_width + _SHELF_PAD
        routes = []
        for s in (side, -side):
            edge_x = right if s > 0 else left
            signed_shelf = s * shelf_len
            for off in hole_offsets:
                bend_x = edge_x + s * off
                dx = bend_x - cx
                abs_dx = abs(dx)
                for ang in angles_rad:
                    abs_dy = abs_dx * math.tan(ang)
                    for sy in sign_ys:
                        dy = sy * abs_dy
                        bend_y = cy + dy
                        dist = math.hypot(dx, dy)
                        tip_x = cx + radius * (dx / dist)
                        tip_y = cy + radius * (dy / dist)
                        diag = LineString([(tip_x, tip_y), (bend_x, bend_y)])
                        if any(diag.distance(ob) <= gap_val for ob in other_boxes):
                            continue
                        if any(diag.distance(pt) <= lim for pt, lim in other_holes):
                            continue
                        routes.append([tip_x, tip_y, bend_x, bend_y, signed_shelf])
        callouts.append(
            {
                "id": hole_id,
                "text": text,
                "text_width": text_width,
                "routes": routes,
            }
        )

    return requests, callouts


def from_draft(path, dims, holes, *, native=None, extra=(), gap=.8, budget=20000):
    """Read-only additive planning on supported, already scanned A4 drafts.
    Request indices use the scanner view ordering. Never delete or move existing marks.
    """
    from sheet_scan import inspect_sheet, recognize, audit, xy, get
    from sheet_layout import plan
    meta = inspect_sheet(path, native=native, layout=True)
    if meta['status'] != 'CLEAR_SCOPED' or meta['paper'] != 'A4':
        raise ValueError('need a clear A4 draft with supported entities')
    views = meta['views']
    requests, notes = expand(views, dims, holes, gap=gap)
    _, objects, _, _ = recognize(path, native=native)
    fixed = list(meta['layout_hint']['obstacles']) + list(extra)
    for item in objects:
        if item['kind'] in ('leader','rail') or item.get('owner'):
            fixed.append(list(item['geom'].buffer(.25).bounds))
    circles = []
    for ent in audit.parse_dxf(path)[1]:
        t = ent['tags']
        if ent['kind']=='CIRCLE' and get(t,8).startswith('01'):
            circles.append((*xy(t), float(get(t,40))))
    for target, note in zip(holes, notes, strict=True):
        center = target['center']
        matched = [i for i,(x,y,r) in enumerate(circles) if math.dist((x,y),center)<.001
                   and abs(r-target['radius'])<.001]
        if len(matched)!=1:
            raise ValueError('need one matching circle for '+target['id'])
        other = [(Point(x,y),r+gap+1) for i,(x,y,r) in enumerate(circles) if i!=matched[0]]
        note['routes'] = [q for q in note['routes']
                          if all(LineString([q[:2],q[2:4]]).distance(p)>lim for p,lim in other)]
    cfg = dict(views=views,requests=requests,callouts=notes,frame=meta['frame'],
               obstacles=fixed,gap=gap,budget=budget)
    return cfg, plan(**cfg)


if __name__=='__main__':
    import argparse
    import json
    from pathlib import Path
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dxf",type=Path)
    parser.add_argument("requests",type=Path)
    args=parser.parse_args()
    try:
        _, result=from_draft(args.dxf,**_read_json(args.requests))
    except (KeyError,TypeError,ValueError,OSError) as e:
        parser.error(str(e))
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
    raise SystemExit(int(result["status"]!="OK"))
