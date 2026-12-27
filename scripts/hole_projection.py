"""DXF and sampled AutoCAD PDF checker for cylindrical through-hole projections."""
from __future__ import annotations

import math
from typing import Any
from audit_gb_drawing import get_tag
import drawing_profile as dp

EPS = 1e-5
VISIBLE_LAYER = "01_粗实线_轮廓"
HIDDEN_LAYER = "03_细虚线_不可见"

_HOLE_KEYS = frozenset({"id", "diameter_mm", "end", "profiles"})
_END_KEYS = frozenset({"center", "scale"})
_PROFILE_KEYS = frozenset({"view", "axis", "center", "scale", "spans"})

def _require_exact_keys(obj: Any, expected: frozenset[str], label: str) -> dict[str, Any]:
    if not isinstance(obj, dict):
        raise ValueError(f"{label} must be an object")
    keys = set(obj.keys())
    if keys != expected:
        missing = sorted(expected - keys)
        extra = sorted(keys - expected)
        raise ValueError(f"{label} has invalid keys (missing={missing}, extra={extra})")
    return obj


def _require_number(val: Any, label: str, *, positive: bool = False) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"{label} must be a finite number")
    try:
        num = float(val)
    except OverflowError as exc:
        raise ValueError(f"{label} out of range") from exc
    if not math.isfinite(num):
        raise ValueError(f"{label} must be finite")
    if positive and num <= 0.0:
        raise ValueError(f"{label} must be positive")
    return num


def _require_nonempty_str(val: Any, label: str) -> str:
    if not isinstance(val, str) or not val.strip():
        raise ValueError(f"{label} must be a non-empty string")
    return val.strip()


def validate_holes(holes: Any) -> list[dict[str, Any]]:
    if not isinstance(holes, list) or not holes:
        raise ValueError("holes must be a non-empty list")

    validated: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for idx, raw_hole in enumerate(holes):
        h_lbl = f"holes[{idx}]"
        hole = _require_exact_keys(raw_hole, _HOLE_KEYS, h_lbl)

        hid = _require_nonempty_str(hole["id"], f"{h_lbl}.id")
        if hid in seen_ids:
            raise ValueError(f"Duplicate hole id: {hid!r}")
        seen_ids.add(hid)

        diameter = _require_number(hole["diameter_mm"], f"{h_lbl}.diameter_mm", positive=True)

        end = _require_exact_keys(hole["end"], _END_KEYS, f"{h_lbl}.end")
        end_center = end["center"]
        if not isinstance(end_center, list) or len(end_center) != 2:
            raise ValueError(f"{h_lbl}.end.center must be a 2-element list")
        ecx = _require_number(end_center[0], f"{h_lbl}.end.center[0]")
        ecy = _require_number(end_center[1], f"{h_lbl}.end.center[1]")
        end_scale = _require_number(end["scale"], f"{h_lbl}.end.scale", positive=True)

        raw_profiles = hole["profiles"]
        if not isinstance(raw_profiles, list) or not raw_profiles:
            raise ValueError(f"{h_lbl}.profiles must be a non-empty list")

        seen_views: set[str] = set()
        profiles: list[dict[str, Any]] = []
        for pidx, raw_prof in enumerate(raw_profiles):
            p_lbl = f"{h_lbl}.profiles[{pidx}]"
            prof = _require_exact_keys(raw_prof, _PROFILE_KEYS, p_lbl)

            view = _require_nonempty_str(prof["view"], f"{p_lbl}.view")
            if view in seen_views:
                raise ValueError(f"{h_lbl} has duplicate profile view: {view!r}")
            seen_views.add(view)

            axis = prof["axis"]
            if not isinstance(axis, str) or axis not in ("x", "y"):
                raise ValueError(f"{p_lbl}.axis must be 'x' or 'y'")

            pcenter = _require_number(prof["center"], f"{p_lbl}.center")
            pscale = _require_number(prof["scale"], f"{p_lbl}.scale", positive=True)

            raw_spans = prof["spans"]
            if not isinstance(raw_spans, list) or not raw_spans:
                raise ValueError(f"{p_lbl}.spans must be a non-empty list")

            spans: list[tuple[float, float]] = []
            prev_hi: float | None = None
            for sidx, raw_span in enumerate(raw_spans):
                s_lbl = f"{p_lbl}.spans[{sidx}]"
                if not isinstance(raw_span, list) or len(raw_span) != 2:
                    raise ValueError(f"{s_lbl} must be a 2-element list")
                lo = _require_number(raw_span[0], f"{s_lbl}[0]")
                hi = _require_number(raw_span[1], f"{s_lbl}[1]")
                if hi - lo <= EPS:
                    raise ValueError(f"{s_lbl} must have positive length (start < end)")
                if prev_hi is not None and lo - prev_hi <= EPS:
                    raise ValueError(f"{s_lbl} must be strictly greater than previous span end")
                prev_hi = hi
                spans.append((lo, hi))

            if any(profile["axis"] == axis and profile["center"] == pcenter and
                   profile["scale"] == pscale and profile["spans"] == spans for profile in profiles):
                raise ValueError(f"{p_lbl}: duplicate profile geometry")
            profiles.append({
                "view": view,
                "axis": axis,
                "center": pcenter,
                "scale": pscale,
                "spans": spans,
            })

        if any(not math.isfinite(diameter * scale) or diameter * scale <= 2*EPS
               for scale in [end_scale] + [prof["scale"] for prof in profiles]):
            raise ValueError(f"{h_lbl} has unresolvable plotted diameter")
        if any(other["end"]["center"] == (ecx, ecy) for other in validated):
            raise ValueError("duplicate projected hole center in end view")
        validated.append({
            "id": hid,
            "diameter_mm": diameter,
            "end": {"center": (ecx, ecy), "scale": end_scale},
            "profiles": profiles,
        })

    return validated


def _parse_float(tags: list[tuple[int, str]], code: int, *, required: bool = False, default: float = 0.0) -> float | None:
    raw = get_tag(tags, code)
    if raw is None:
        return None if required else default
    if isinstance(raw, bool):
        return None
    try:
        val = float(str(raw).strip())
    except ValueError:
        return None
    return val if math.isfinite(val) else None


def _parse_int_flag(tags: list[tuple[int, str]], code: int, default: int = 0) -> int | None:
    raw = get_tag(tags, code)
    if raw is None:
        return default
    if isinstance(raw, bool):
        return None
    try:
        return int(str(raw).strip())
    except ValueError:
        return None


def _is_positive_xy_normal(tags: list[tuple[int, str]]) -> bool:
    nx = _parse_float(tags, 210, default=0.0)
    ny = _parse_float(tags, 220, default=0.0)
    nz = _parse_float(tags, 230, default=1.0)
    if nx is None or ny is None or nz is None:
        return False
    norm = math.hypot(nx, ny, nz)
    return norm > EPS and nz > 0.0 and abs(nx) <= EPS * norm and abs(ny) <= EPS * norm


_CAD_HIDDEN_LINETYPES = frozenset(
    {"HIDDEN", "HIDDEN2", "HIDDENX2", "DASHED", "DASHED2", "ACAD_ISO02W100", "ISO02W100", "JIS_02_1.0"}
)


def _is_compatible_hidden_linetype(raw_lt: Any, *, strict_gb: bool = True) -> bool:
    if raw_lt is None:
        return True
    lt = str(raw_lt).strip().upper()
    if lt == "BYLAYER":
        return True
    return lt in ({"HIDDEN", "HIDDEN2"} if strict_gb else _CAD_HIDDEN_LINETYPES)


def _extract_geometry(
    entities: Any,
    *,
    profile: Any = None,
    layer_table: dict[str, dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    prof = dp.bind_profile(profile, None, entities)
    visible_circles: list[dict[str, Any]] = []
    visible_lines: list[dict[str, Any]] = []
    hidden_lines: list[dict[str, Any]] = []

    for ent in entities:
        if not isinstance(ent, dict):
            continue
        kind = ent.get("kind")
        if kind not in ("LINE", "CIRCLE"):
            continue
        tags = ent.get("tags")
        if not isinstance(tags, (list, tuple)):
            continue

        layer = get_tag(tags, 8)
        if not isinstance(layer, str):
            continue
        is_vis = prof.entity_has_role(ent, "contour", layer_table=layer_table)
        is_hid = prof.entity_has_role(ent, "hidden", layer_table=layer_table)
        if not (is_vis or is_hid):
            continue

        # Modelspace (67 == 0) and visible (60 == 0) only.
        if _parse_int_flag(tags, 67, default=0) != 0:
            continue
        if _parse_int_flag(tags, 60, default=0) != 0:
            continue

        # Planar XY with positive +Z normal and zero 3D thickness.
        if not _is_positive_xy_normal(tags):
            continue
        thickness = _parse_float(tags, 39, default=0.0)
        if thickness is None or abs(thickness) > EPS:
            continue

        raw_handle = get_tag(tags, 5)
        handle = str(raw_handle).strip() if raw_handle is not None else ""

        if kind == "CIRCLE":
            if not is_vis:
                continue
            cx = _parse_float(tags, 10, required=True)
            cy = _parse_float(tags, 20, required=True)
            cz = _parse_float(tags, 30, default=0.0)
            r = _parse_float(tags, 40, required=True)
            if cx is None or cy is None or cz is None or r is None:
                continue
            if (abs(cz) > EPS or r <= EPS or
                    get_tag(tags, 6, "BYLAYER").strip().upper() not in ("CONTINUOUS", "BYLAYER")):
                continue
            visible_circles.append({"cx": cx, "cy": cy, "r": r, "handle": handle})
        else:
            x1 = _parse_float(tags, 10, required=True)
            y1 = _parse_float(tags, 20, required=True)
            z1 = _parse_float(tags, 30, default=0.0)
            x2 = _parse_float(tags, 11, required=True)
            y2 = _parse_float(tags, 21, required=True)
            z2 = _parse_float(tags, 31, default=0.0)
            if None in (x1, y1, z1, x2, y2, z2):
                continue
            assert x1 is not None and y1 is not None and z1 is not None
            assert x2 is not None and y2 is not None and z2 is not None
            if abs(z1) > EPS or abs(z2) > EPS:
                continue
            if math.hypot(x2 - x1, y2 - y1) <= EPS:
                continue

            if is_vis:
                visible_lines.append({"x1": x1, "y1": y1, "x2": x2, "y2": y2, "handle": handle})
            if is_hid:
                raw_lt = get_tag(tags, 6)
                lt_str = str(raw_lt).strip() if raw_lt is not None else None
                hidden_lines.append({
                    "x1": x1,
                    "y1": y1,
                    "x2": x2,
                    "y2": y2,
                    "handle": handle,
                    "linetype": lt_str,
                    "linetype_ok": _is_compatible_hidden_linetype(lt_str, strict_gb=prof.is_default_gb_skill),
                })

    return visible_circles, visible_lines, hidden_lines


def _line_interval_on_wall(line: dict[str, Any], axis: str, wall_coord: float) -> tuple[float, float] | None:
    if axis == "y":
        if abs(line["x1"] - wall_coord) <= EPS and abs(line["x2"] - wall_coord) <= EPS:
            y1, y2 = line["y1"], line["y2"]
            return (y1, y2) if y1 <= y2 else (y2, y1)
    else:
        if abs(line["y1"] - wall_coord) <= EPS and abs(line["y2"] - wall_coord) <= EPS:
            x1, x2 = line["x1"], line["x2"]
            return (x1, x2) if x1 <= x2 else (x2, x1)
    return None


def _intervals_overlap(a0: float, a1: float, b0: float, b1: float) -> bool:
    return min(a1, b1) - max(a0, b0) > EPS


def _fmt_handle(handle: str) -> str:
    return handle if handle else "<none>"


def check_holes(
    entities: Any,
    holes: Any,
    *,
    profile: Any = None,
    layer_table: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Verify cylindrical through-hole end circles and profile hidden lines in DXF."""
    validated = validate_holes(holes)
    entities = list(entities)
    coverage_profile = dp.bind_profile(profile, None, entities)
    visible_circles, visible_lines, hidden_lines = _extract_geometry(
        entities, profile=coverage_profile, layer_table=layer_table
    )

    warnings = []
    coverage = dp.probe_coverage(coverage_profile, warnings, entities, ("contour", "hidden"), layer_table)
    results: list[dict[str, Any]] = []

    for hole in validated:
        hid = hole["id"]
        diameter = hole["diameter_mm"]
        findings: list[str] = warnings.copy()
        handles: list[str] = []
        seen_handles: set[str] = set()
        segments: list[list[float]] = []

        def add_handle(h: str) -> None:
            if h and h not in seen_handles:
                seen_handles.add(h)
                handles.append(h)

        # 1. End view visible CIRCLE check.
        ecx, ecy = hole["end"]["center"]
        exp_r = diameter * hole["end"]["scale"] / 2.0
        matched_circles = [
            c for c in visible_circles
            if abs(c["cx"] - ecx) <= EPS and abs(c["cy"] - ecy) <= EPS and abs(c["r"] - exp_r) <= EPS
        ]
        if len(matched_circles) == 1:
            add_handle(matched_circles[0]["handle"])
        elif len(matched_circles) == 0:
            findings.append(
                f"end view: missing visible CIRCLE on {VISIBLE_LAYER} at ({ecx:g}, {ecy:g}) R={exp_r:g}"
            )
        else:
            for c in matched_circles:
                add_handle(c["handle"])
            hlist = ", ".join(_fmt_handle(c["handle"]) for c in matched_circles)
            findings.append(
                f"end view: duplicate visible CIRCLEs ({len(matched_circles)}) on {VISIBLE_LAYER} "
                f"at ({ecx:g}, {ecy:g}) R={exp_r:g} (handles: {hlist})"
            )

        # 2. Profile views hidden LINE walls & visible conflict checks.
        for prof in hole["profiles"]:
            view = prof["view"]
            axis = prof["axis"]
            pcenter = prof["center"]
            half_w = diameter * prof["scale"] / 2.0
            spans: list[tuple[float, float]] = prof["spans"]
            range_lo, range_hi = spans[0][0], spans[-1][1]

            for side, wall_coord in (("-", pcenter - half_w), ("+", pcenter + half_w)):
                for lo, hi in spans:
                    if axis == "y":
                        segments.append([wall_coord, lo, wall_coord, hi])
                    else:
                        segments.append([lo, wall_coord, hi, wall_coord])

                exact_by_span: list[list[dict[str, Any]]] = [[] for _ in spans]
                for ln in hidden_lines:
                    iv = _line_interval_on_wall(ln, axis, wall_coord)
                    if iv is None:
                        continue
                    s0, s1 = iv
                    if not _intervals_overlap(s0, s1, range_lo, range_hi):
                        continue
                    if not ln["linetype_ok"]:
                        findings.append(
                            f"profile '{view}' {side} wall ({wall_coord:g}): hidden LINE [{s0:g}, {s1:g}] "
                            f"on {HIDDEN_LAYER} has incompatible linetype override {ln['linetype']!r} "
                            f"(handle: {_fmt_handle(ln['handle'])})"
                        )
                        continue

                    matched_idx: int | None = None
                    for sidx, (lo, hi) in enumerate(spans):
                        if abs(s0 - lo) <= EPS and abs(s1 - hi) <= EPS:
                            matched_idx = sidx
                            break

                    if matched_idx is not None:
                        exact_by_span[matched_idx].append(ln)
                    else:
                        findings.append(
                            f"profile '{view}' {side} wall ({wall_coord:g}): excess/overlapping/bridging "
                            f"hidden LINE [{s0:g}, {s1:g}] within [{range_lo:g}, {range_hi:g}] "
                            f"(handle: {_fmt_handle(ln['handle'])})"
                        )

                for (lo, hi), matched_lns in zip(spans, exact_by_span):
                    if len(matched_lns) == 1:
                        add_handle(matched_lns[0]["handle"])
                    elif len(matched_lns) == 0:
                        findings.append(
                            f"profile '{view}' {side} wall ({wall_coord:g}): missing hidden LINE "
                            f"on {HIDDEN_LAYER} for span [{lo:g}, {hi:g}]"
                        )
                    else:
                        for ln in matched_lns:
                            add_handle(ln["handle"])
                        hlist = ", ".join(_fmt_handle(ln["handle"]) for ln in matched_lns)
                        findings.append(
                            f"profile '{view}' {side} wall ({wall_coord:g}): duplicate hidden LINEs "
                            f"({len(matched_lns)}) for span [{lo:g}, {hi:g}] (handles: {hlist})"
                        )

                for ln in visible_lines:
                    iv = _line_interval_on_wall(ln, axis, wall_coord)
                    if iv is None:
                        continue
                    s0, s1 = iv
                    hit_spans = [(lo, hi) for lo, hi in spans if _intervals_overlap(s0, s1, lo, hi)]
                    if hit_spans:
                        span_desc = ", ".join(f"[{lo:g}, {hi:g}]" for lo, hi in hit_spans)
                        findings.append(
                            f"profile '{view}' {side} wall ({wall_coord:g}): conflicting visible LINE "
                            f"[{s0:g}, {s1:g}] on {VISIBLE_LAYER} overlaps span(s) {span_desc} "
                            f"(handle: {_fmt_handle(ln['handle'])})"
                        )

        results.append({
            **coverage,
            "id": hid,
            "status": "PASS" if not findings else "FAIL",
            "findings": findings,
            "handles": handles,
            "segments": segments,
        })

    return results


# The print profile uses the standard AutoCAD layered vector export, with separate
# stroked LINE dashes. Distances below are plot readback limits in paper mm.
PLOT_EPS = .13
MAX_GAP = 1.6
INK_DPI = 360


def _print_issues(pdf_path, checks, holes, *, radial_eps=PLOT_EPS, profile=None, pdf_document=None):
    """Require matching printed strokes and raster samples, without PDF comments."""
    import fitz
    from drawing_io import open_pdf
    prof = dp.resolve_profile(profile)
    mm = 25.4 / 72
    with open_pdf(pdf_path, pdf_document) as doc:
        if len(doc) != 1:
            raise ValueError("expected a single-page PDF")
        page = doc[0]
        rot, height = page.rotation_matrix, page.rect.height
        display = page.get_displaylist(annots=False)

        # Batch repeated ink probes on small, single-sheet plots. A4 at 360 dpi
        # is ~12.4 MB grayscale. Keep the clipped path for larger sheets.
        matrix = fitz.Matrix(INK_DPI / 72, INK_DPI / 72)
        rect = (page.rect * matrix).irect
        cached = None
        if len(checks) >= 3 and rect.width * rect.height <= 16_000_000:
            raster = display.get_pixmap(matrix=matrix, colorspace=fitz.csGRAY, alpha=False)
            cached = raster.samples_mv

        def xy(q):
            q = q * rot
            return q.x * mm, (height - q.y) * mm

        def ink(x, y):
            px, py = x / mm, height - y / mm
            r = .09 / mm
            clip = fitz.Rect(px-r, py-r, px+r, py+r) & page.rect
            if clip.is_empty:
                return False
            if cached is not None:
                area = (clip * matrix).irect & raster.irect
                for ypx in range(area.y0, area.y1):
                    start = (ypx - raster.y)*raster.stride + area.x0 - raster.x
                    if any(v < 160 for v in cached[start:start+area.width]):
                        return True
                return False
            pix = display.get_pixmap(matrix=matrix,
                                     colorspace=fitz.csGRAY, clip=clip, alpha=False)
            return any(v < 160 for v in pix.samples)

        paths, pdf_mode, bands, unclassified = dp.pdf_vectors(page, prof)
        lines, curves = [], []
        for path in paths:
            has_ocg = dp.pdf_uses_layer_mapping(path, prof)
            is_vis = dp.pdf_path_matches_role(path, prof, "contour", has_ocg=has_ocg, stroke_bands=bands)
            is_hid = dp.pdf_path_matches_role(path, prof, "hidden", has_ocg=has_ocg, stroke_bands=bands)
            if (not (is_vis or is_hid) or path["type"] not in ("s", "fs")
                    or not path.get("color") or max(path["color"]) > .6
                    or (path.get("stroke_opacity") or 0) <= 0):
                continue
            dash_info = dp.pdf_parse_dash_array(path.get("dashes"))
            if dash_info is not None:
                # Native PDF dash arrays: expand into printed dash sub-segments for non-OCG fallback or non-gb_skill profiles.
                if is_hid and (not has_ocg or not prof.is_default_gb_skill):
                    for item in path["items"]:
                        if item[0] == "l":
                            lines.extend(dp.pdf_expand_dashed_segment(xy(item[1]), xy(item[2]), *dash_info))
                continue
            for item in path["items"]:
                if item[0] == "l" and is_hid:
                    lines.append((xy(item[1]), xy(item[2])))
                elif item[0] == "c" and is_vis:
                    curves.append([xy(q) for q in item[1:]])

        def circle_ok(cx, cy, r):
            # Actual curve points, not Bezier control points or bounding boxes.
            sectors = set()
            for pts in curves:
                if any(abs(math.dist(q, (cx, cy))-r) > radial_eps for q in (pts[0], pts[-1])):
                    continue
                for i in range(17):
                    t = i / 16
                    weights = ((1-t)**3, 3*t*(1-t)**2, 3*t*t*(1-t), t**3)
                    x, y = (sum(w*v for w, v in zip(weights, vals)) for vals in zip(*pts))
                    if abs(math.hypot(x-cx, y-cy)-r) > radial_eps:
                        continue
                    k = int((math.atan2(y-cy, x-cx) % math.tau) * 16 / math.tau) % 16
                    if not ink(x, y):
                        return False
                    sectors.add(k)
            return len(sectors) == 16

        def wall_problem(seg):
            a, b = seg[:2], seg[2:]
            axis = int(a[0] == b[0])
            lo, hi, fixed = a[axis], b[axis], a[1-axis]
            intervals = []
            for p, q in lines:
                if max(abs(u[1-axis]-fixed) for u in (p, q)) > PLOT_EPS:
                    continue
                start, end = sorted([p[axis], q[axis]])
                if min(end, hi)-max(start, lo) > PLOT_EPS:
                    intervals.append((start, end))
            merged = []
            for start, end in sorted(intervals):
                if not merged or start > merged[-1][1] + .12:
                    merged.append([start, end])
                else:
                    merged[-1][1] = max(end, merged[-1][1])
            if len(merged) < 2:
                return "expected separate dashes"
            if abs(merged[0][0]-lo) > PLOT_EPS or abs(merged[-1][1]-hi) > PLOT_EPS:
                return "dash endpoints"
            if any(v[0]-u[1] > MAX_GAP for u, v in zip(merged, merged[1:])):
                return "missing dash"
            for start, end in merged:
                c = (start+end)/2
                if not (ink(fixed, c) if axis else ink(c, fixed)):
                    return "covered dash"
            return None

        for check, hole in zip(checks, holes, strict=True):
            end = hole["end"]
            if not circle_ok(*end["center"], hole["diameter_mm"] * end["scale"]/2):
                check["findings"].append(f"PDF end-circle samples incomplete at {end['center']}")
            for seg in check["segments"]:
                issue = wall_problem(seg)
                if issue:
                    check["findings"].append(f"PDF {issue} at {seg}")
            check["pdf_mode"] = pdf_mode
            check["unclassified_strokes"] = unclassified
            check["status"] = "FAIL" if check["findings"] else "PASS"
        return pdf_mode


def review_holes(parsed, pdf, holes, *, profile=None, pdf_document=None):
    tables, entities = parsed
    prof = dp.bind_profile(profile, tables, entities)
    ltab = dp.parse_layer_table(tables)
    for entity in entities:
        tags = entity["tags"]
        if not ltab.get(get_tag(tags, 8, "0"), {}).get("printable", True) and any(
            prof.entity_has_role(entity, role, layer_table=ltab) for role in ("contour", "hidden")
        ):
            raise ValueError("hole check needs printable contour and hidden layers")
    if not prof.entity_role_rules and not prof.is_partial:
        hid_styles = {"HIDDEN", "HIDDEN2"} if prof.is_default_gb_skill else set(_CAD_HIDDEN_LINETYPES)
        for role, styles in (("contour", {"CONTINUOUS"}), ("hidden", hid_styles)):
            entries = [e["tags"] for e in tables["LAYER"] if prof.layer_has_role(get_tag(e["tags"], 2, ""), role)]
            if prof.is_default_gb_skill and len(entries) != 1:
                raise ValueError(f"hole check needs printable layer for role {role} with compatible style")
            if not entries or any(
                    get_tag(ent, 6, "").upper() not in styles
                    or int(get_tag(ent, 70, 0)) & 1 or int(get_tag(ent, 62, 0)) < 0
                    or int(get_tag(ent, 290, 1)) == 0 for ent in entries):
                raise ValueError(f"hole check needs printable layer for role {role} with compatible style")
    results = check_holes(entities, holes, profile=prof, layer_table=ltab)
    _print_issues(pdf, results, holes, profile=prof, pdf_document=pdf_document)
    return results


def review_printed_circles(pdf, patterns, *, profile=None, pdf_document=None):
    """One PDF pass for all declared visible circle groups. No wall inference."""
    prof = dp.resolve_profile(profile)
    checks, holes, owners = [], [], []
    out = {p["id"]: {"pdf_sampled": 0, "pdf_matched": 0, "findings": []} for p in patterns}
    for p in patterns:
        for x, y, diameter in p["circles"]:
            center = [round(v + offset*p["scale"], 8) for v, offset in zip(p["origin"], (x, y))]
            holes.append({"end": {"center": center, "scale": p["scale"]}, "diameter_mm": diameter})
            checks.append({"segments": [], "findings": []})
            owners.append(out[p["id"]])
    # Measured D4 curve endpoints deviate by up to .057 mm from nominal.
    _print_issues(pdf, checks, holes, radial_eps=.08, profile=prof, pdf_document=pdf_document)
    for row, check in zip(owners, checks, strict=True):
        row["pdf_sampled"] += 1
        row["pdf_matched"] += int(not check["findings"])
        row["findings"].extend(check["findings"])
    return out


if __name__ == "__main__":
    import sheet_normalize as sn
    try:
        import argparse
        import json
        from pathlib import Path
        from _common import read_json as _read_json

        ap = argparse.ArgumentParser(description=__doc__)
        ap.add_argument("dxf", type=Path)
        ap.add_argument("holes_json", type=Path)
        dp.add_profile_args(ap)
        args = ap.parse_args()
        prof = dp.profile_from_args(args)
        norm_dxf = sn.prepare_dxf(args.dxf, layout_name=args.layout_name)
        parsed = norm_dxf.tables, norm_dxf.entities
        res = review_holes(parsed, args.dxf.with_suffix(".pdf"), _read_json(args.holes_json), profile=prof)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        raise SystemExit(int(any(r["status"] != "PASS" for r in res)))
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, IndexError, ArithmeticError) as exc:
        print(json.dumps({"status": "UNVERIFIED", "reason": str(exc)}, ensure_ascii=False))
        raise SystemExit(2)
