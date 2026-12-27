"""Shelf, marker, BOM and anchor checks in paper millimetres."""
from __future__ import annotations

import math
from typing import Any
import drawing_profile as dp

LEADER_LAYER = "13_装配序号"
BOM_LAYER = "10_文字与技术要求"
TOL = 0.001
_TOL_EPS = TOL + 1e-12
SHELF_DROP = 4.76
SHELF_WIDTH = 15.0
DOT_RADIUS = 0.75


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _as_finite_float(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a finite number")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite")
    return result


def _parse_cfg(
    cfg: Any,
) -> tuple[
    list[tuple[int, str, int, float, float, str]],
    tuple[float, float, float, float, float],
]:
    if not isinstance(cfg, dict) or set(cfg.keys()) != {"rows", "bom"}:
        raise ValueError("cfg must be a dict with exact keys 'rows' and 'bom'")

    rows_raw = cfg["rows"]
    if not isinstance(rows_raw, (list, tuple)) or not rows_raw:
        raise ValueError("cfg['rows'] must be a non-empty list")

    rows: list[tuple[int, str, int, float, float, str]] = []
    for idx, row in enumerate(rows_raw, start=1):
        if not isinstance(row, (list, tuple)) or len(row) != 6:
            raise ValueError(f"row {idx} must have 6 fields")
        num, name, qty, x, y, marker = row
        if not _is_strict_int(num) or num != idx:
            raise ValueError(
                f"row {idx} number must be ascending contiguous int starting at 1"
            )
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"row {idx} name must be a non-empty string")
        if not _is_strict_int(qty) or qty < 1:
            raise ValueError(f"row {idx} quantity must be a positive int")
        xf = _as_finite_float(x, f"row {idx} x")
        yf = _as_finite_float(y, f"row {idx} y")
        if not isinstance(marker, str) or marker not in ("dot", "arrow"):
            raise ValueError(f"row {idx} marker must be 'dot' or 'arrow'")
        rows.append((num, name, qty, xf, yf, marker))

    bom_raw = cfg["bom"]
    if not isinstance(bom_raw, (list, tuple)) or len(bom_raw) != 5:
        raise ValueError("cfg['bom'] must have 5 numeric fields")
    x_no, x_name, x_qty, y_first, pitch = (
        _as_finite_float(v, f"bom[{i}]") for i, v in enumerate(bom_raw)
    )
    if abs(pitch) <= 2*TOL or len({x_no, x_name, x_qty}) != 3:
        raise ValueError("BOM cells must be distinct")

    return rows, (x_no, x_name, x_qty, y_first, pitch)


def validate_leaders(cfg: Any) -> None:
    """Validate leader and BOM configuration; raise ValueError if malformed."""
    _parse_cfg(cfg)


def _parse_dxf_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        f = float(value)
        return f if math.isfinite(f) else None
    if isinstance(value, str):
        try:
            f = float(value.strip())
        except ValueError:
            return None
        return f if math.isfinite(f) else None
    return None


def _strip_mtext_format(text: str) -> str:
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in "{}":
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            nxt = text[i + 1]
            if nxt in "\\{}":
                out.append(nxt)
                i += 2
                continue
            if nxt == "~":
                out.append(" ")
                i += 2
                continue
            if nxt in "LlOoKk":
                i += 2
                continue
            if nxt == "P":
                out.append("\n")
                i += 2
                continue
            if nxt in "ACcFfHhpQqTtWw":
                semi = text.find(";", i + 2)
                if semi != -1:
                    i = semi + 1
                    continue
        out.append(ch)
        i += 1
    return "".join(out)


def _pt_close(a: tuple[float, float], b: tuple[float, float]) -> bool:
    return math.hypot(a[0] - b[0], a[1] - b[1]) <= _TOL_EPS


def _is_shelf(
    p0: tuple[float, float], p1: tuple[float, float], tx: float, ty: float
) -> bool:
    x0, y0 = p0
    x1, y1 = p1
    return (
        abs(y0 - y1) <= _TOL_EPS
        and abs((x0 + x1) * 0.5 - tx) <= _TOL_EPS
        and any(abs(abs(x1 - x0) - width) <= _TOL_EPS
                and abs((y0 + y1) * .5 - (ty - drop)) <= _TOL_EPS
                for width, drop in ((SHELF_WIDTH, SHELF_DROP), (10., 3.4)))
    )


def _parse_entity(eid: int, raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    kind_raw = raw.get("kind")
    kind = kind_raw.strip().upper() if isinstance(kind_raw, str) else ""
    tags_raw = raw.get("tags")
    if not isinstance(tags_raw, (list, tuple)):
        return None

    layer: str | None = None
    t1: str | None = None
    t3: list[str] = []
    nums: dict[int, float | None] = {}

    for tag in tags_raw:
        if not isinstance(tag, (list, tuple)) or len(tag) != 2:
            continue
        code, val = tag
        if not _is_strict_int(code):
            continue
        if code == 8 and isinstance(val, str):
            layer = val
        elif code == 1 and isinstance(val, str):
            t1 = val
        elif code == 3 and isinstance(val, str):
            t3.append(val)
        elif code in (10, 20, 11, 21, 12, 22, 13, 23, 40, 60, 67):
            nums[code] = _parse_dxf_float(val)

    x0, y0 = nums.get(10), nums.get(20)
    x1, y1 = nums.get(11), nums.get(21)
    p0 = (x0, y0) if x0 is not None and y0 is not None else None
    p1 = (x1, y1) if x1 is not None and y1 is not None else None
    text = ("".join(t3) + t1) if t1 is not None else None
    return {
        "id": eid,
        "kind": kind,
        "layer": layer,
        "p0": p0,
        "p1": p1,
        "r": nums.get(40),
        "tail": [(nums.get(k), nums.get(k+10)) for k in (11, 12, 13)],
        "hidden": nums.get(60, 0) != 0 or nums.get(67, 0) != 0,
        "text": text,
    }


def _shape_ok(solids, marker, tip, shelf):
    # Check arrow direction, not just existence of a SOLID at the right tip.
    if any(None in p for e in solids for p in e["tail"]):
        return False
    if marker == "arrow":
        if len(solids) != 1 or shelf is None or math.dist(tip, shelf) < TOL:
            return False
        a, b, c = solids[0]["tail"]
        unit = [(u-v)/math.dist(tip, shelf) for u, v in zip(shelf, tip)]
        base = (tip[0]+4.5*unit[0], tip[1]+4.5*unit[1])
        plus = (base[0]-.75*unit[1], base[1]+.75*unit[0])
        minus = (base[0]+.75*unit[1], base[1]-.75*unit[0])
        return _pt_close(b, c) and ((_pt_close(a, plus) and _pt_close(b, minus))
                                    or (_pt_close(a, minus) and _pt_close(b, plus)))
    for i in range(4):
        def vertex(k):
            angle = (i+k)*math.pi/2
            return tip[0]+DOT_RADIUS*math.cos(angle), tip[1]+DOT_RADIUS*math.sin(angle)
        if not any(all(_pt_close(p, vertex(k)) for p, k in zip(e["tail"], (0, 1, .5)))
                   for e in solids):
            return False
    return True


def review_leaders(entities: Any, cfg: Any, *, profile: Any = None, layer_table=None) -> dict[str, Any]:
    """Review DXF leader callouts and BOM rows against cfg."""
    ent_list = list(entities) if (entities is not None and not isinstance(entities, (str, bytes, dict)) and hasattr(entities, "__iter__")) else []
    prof = dp.bind_profile(profile, None, ent_list)
    rows, (x_no, x_name, x_qty, y_first, pitch) = _parse_cfg(cfg)

    leader_entities: dict[int, dict[str, Any]] = {}
    leader_mtexts: list[dict[str, Any]] = []
    leader_lines: list[dict[str, Any]] = []
    leader_circles: list[dict[str, Any]] = []
    leader_solids: list[dict[str, Any]] = []
    bom_mtexts: list[dict[str, Any]] = []

    for idx, raw in enumerate(ent_list):
        ent = _parse_entity(idx, raw)
        if ent is None or not isinstance(ent["layer"], str):
            continue
        if ent["hidden"]:
            continue
        layer = ent["layer"]
        kind = ent["kind"]
        if prof.entity_has_role(raw, "balloon", layer_table=layer_table):
            leader_entities[idx] = ent
            if kind == "MTEXT" and ent["p0"] is not None and ent["text"] is not None:
                leader_mtexts.append(ent)
            elif kind == "LINE" and ent["p0"] is not None and ent["p1"] is not None:
                leader_lines.append(ent)
            elif kind == "CIRCLE" and ent["p0"] is not None:
                leader_circles.append(ent)
            elif kind == "SOLID" and ent["p0"] is not None:
                leader_solids.append(ent)
        elif (
            prof.entity_has_role(raw, "text_notes", layer_table=layer_table)
            and kind in ("MTEXT", "TEXT")
            and ent["p0"] is not None
            and ent["text"] is not None
        ):
            bom_mtexts.append(ent)

    item_findings: dict[int, list[str]] = {row[0]: [] for row in rows}
    owners: dict[int, set[int]] = {}

    def claim(eid: int, num: int) -> None:
        owners.setdefault(eid, set()).add(num)

    for num, name, qty, x, y, marker in rows:
        f_list = item_findings[num]
        num_str = str(num)
        tip = (x, y)
        shelf_anchor = None

        # 1. Leader MTEXT (plain number)
        mtext_hits = [e for e in leader_mtexts if e["text"] == num_str]
        for e in mtext_hits:
            claim(e["id"], num)

        if len(mtext_hits) != 1:
            f_list.append(
                f"item {num}: expected 1 MTEXT '{num_str}' on {LEADER_LAYER}, found {len(mtext_hits)}"
            )
        else:
            tx, ty = mtext_hits[0]["p0"]

            # 2. Horizontal shelf LINE centered below MTEXT (legacy and engine presets)
            shelf_hits = [
                e for e in leader_lines if _is_shelf(e["p0"], e["p1"], tx, ty)
            ]
            for e in shelf_hits:
                claim(e["id"], num)

            shelf_ids = {e["id"] for e in shelf_hits}
            if len(shelf_hits) != 1:
                f_list.append(
                    f"item {num}: expected 1 shelf LINE below MTEXT ({tx:g}, {ty:g}), found {len(shelf_hits)}"
                )
                shelf_anchor = (tx - SHELF_WIDTH * 0.5, ty - SHELF_DROP)
            else:
                sp0, sp1 = shelf_hits[0]["p0"], shelf_hits[0]["p1"]
                shelf_anchor = sp0
            anchors = (sp0, sp1) if len(shelf_hits) == 1 else (shelf_anchor,)

            # 3. Leader LINE connecting shelf endpoint to expected tip (x, y)
            leader_hits = [
                e
                for e in leader_lines
                if e["id"] not in shelf_ids
                and any((_pt_close(e["p0"], p) and _pt_close(e["p1"], tip))
                        or (_pt_close(e["p1"], p) and _pt_close(e["p0"], tip))
                        for p in anchors)
            ]
            for e in leader_hits:
                claim(e["id"], num)
                shelf_anchor = e["p1"] if _pt_close(e["p0"], tip) else e["p0"]

            if len(leader_hits) != 1:
                f_list.append(
                    f"item {num}: expected 1 leader LINE from shelf anchor to ({x:g}, {y:g}), found {len(leader_hits)}"
                )

        # 4. Marker on tip (x, y)
        circles_at_tip = [e for e in leader_circles if _pt_close(e["p0"], tip)]
        solids_at_tip = [e for e in leader_solids if _pt_close(e["p0"], tip)]
        for e in circles_at_tip:
            claim(e["id"], num)
        for e in solids_at_tip:
            claim(e["id"], num)

        if marker == "dot":
            good_circles = [
                e
                for e in circles_at_tip
                if e["r"] is not None and abs(e["r"] - DOT_RADIUS) <= _TOL_EPS
            ]
            if (
                len(good_circles) != 1
                or len(circles_at_tip) != 1
                or len(solids_at_tip) != 4
            ):
                f_list.append(
                    f"item {num}: dot marker at ({x:g}, {y:g}) expected 1 CIRCLE (r={DOT_RADIUS}) "
                    f"and 4 SOLIDs, found {len(good_circles)}/{len(circles_at_tip)} CIRCLEs "
                    f"and {len(solids_at_tip)} SOLIDs"
                )
        else:
            if len(circles_at_tip) != 0 or len(solids_at_tip) != 1:
                f_list.append(
                    f"item {num}: arrow marker at ({x:g}, {y:g}) expected 1 SOLID and 0 CIRCLEs, "
                    f"found {len(solids_at_tip)} SOLIDs and {len(circles_at_tip)} CIRCLEs"
                )

        if not _shape_ok(solids_at_tip, marker, tip, shelf_anchor):
            f_list.append(f"item {num}: malformed or misdirected {marker} at {tip}")

        # 5. BOM cells on the GB/T text layer
        y_row = y_first + (num - 1) * pitch
        bom_cells = (
            ("number", x_no, num_str),
            ("name", x_name, name),
            ("quantity", x_qty, str(qty)),
        )
        for col_label, col_x, expected_val in bom_cells:
            cell_pt = (col_x, y_row)
            cell_hits = [e for e in bom_mtexts if _pt_close(e["p0"], cell_pt)]
            if len(cell_hits) != 1:
                f_list.append(
                    f"item {num}: expected 1 BOM {col_label} MTEXT at ({col_x:g}, {y_row:g}), "
                    f"found {len(cell_hits)}"
                )
            else:
                actual_val = _strip_mtext_format(cell_hits[0]["text"])
                if actual_val != expected_val:
                    f_list.append(
                        f"item {num}: BOM {col_label} mismatch at ({col_x:g}, {y_row:g}): "
                        f"expected {expected_val!r}, got {actual_val!r}"
                    )

    # 6. Detect reused entities across items (order-independent)
    reused_by_item: dict[int, list[str]] = {row[0]: [] for row in rows}
    for eid, item_set in owners.items():
        if len(item_set) > 1:
            ent = leader_entities[eid]
            shared = sorted(item_set)
            shared_str = ",".join(str(i) for i in shared)
            kind = ent["kind"] or "UNKNOWN"
            for num in shared:
                reused_by_item[num].append(
                    f"item {num}: reused {kind} entity on {LEADER_LAYER} (shared by items {shared_str})"
                )

    findings: list[str] = []
    matched = 0
    for row in rows:
        num = row[0]
        combined = item_findings[num] + sorted(reused_by_item[num])
        if not combined:
            matched += 1
        else:
            findings.extend(combined)

    # 7. Detect extra/unclaimed entities on layer '13_装配序号' (order-independent)
    extra_descs: list[str] = []
    for eid, ent in leader_entities.items():
        if eid not in owners:
            kind = ent["kind"] or "UNKNOWN"
            if ent["p0"] is not None:
                pos = f" at ({ent['p0'][0]:g}, {ent['p0'][1]:g})"
            else:
                pos = " (malformed)"
            extra_descs.append(f"extra {kind} entity on {LEADER_LAYER}{pos}")
    findings.extend(sorted(extra_descs))

    return {
        **dp.probe_coverage(prof, findings, ent_list, ("balloon", "text_notes"), layer_table),
        "expected": len(rows),
        "matched": matched,
        "findings": findings,
    }


if __name__ == "__main__":
    import sheet_normalize as sn
    try:
        import argparse
        import json
        from pathlib import Path
        from _common import read_json as _read_json

        ap = argparse.ArgumentParser(description=__doc__)
        ap.add_argument("dxf", type=Path)
        ap.add_argument("cfg_json", type=Path)
        dp.add_profile_args(ap)
        args = ap.parse_args()
        prof_arg = dp.profile_from_args(args)
        norm_dxf = sn.prepare_dxf(args.dxf, layout_name=args.layout_name)
        prof = dp.bind_profile(prof_arg, norm_dxf.tables, norm_dxf.entities)
        res = review_leaders(norm_dxf.entities, _read_json(args.cfg_json), profile=prof,
                             layer_table=dp.parse_layer_table(norm_dxf.tables))
        print(json.dumps(res, ensure_ascii=False, indent=2))
        raise SystemExit(int(bool(res["findings"])))
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, IndexError, ArithmeticError) as exc:
        print(json.dumps({"status": "UNVERIFIED", "reason": str(exc)}, ensure_ascii=False))
        raise SystemExit(2)
