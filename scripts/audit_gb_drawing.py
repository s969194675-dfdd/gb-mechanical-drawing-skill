"""Independent secondary dual-layer GB/T drawing compliance auditor (DXF + PDF, v4).

Supports ISO A4 / A4V / A3 / A2 / A1 / A0 sheets and both Part Drawings and Assembly Drawings:
- Layer 1 DXF entity checks: zero Layer 0, strict 2:1 ByLayer lineweights, single GB_FS font
  (gbenor.shx+gbcbig.shx or FangSong TTF) + DIMSTYLE->DIMTXSTY parity, GB/T 14691 heights,
  %%c vs Latin Ø / Greek φ, ASCII '-', M3..M30 coarse-thread pitch omission, GB/T 16675.2 counterbore
  symbol enforcement, GB/T 131-2006 canonical 0/+90 deg roughness, GB/T 1182 datum integrity,
  small-circle circumference-stopping arrows, inner-frame & TB/BOM overflow (LINE/POLY/CIRCLE/ARC/MTEXT).
- Layer 1 Topology & Projection checks: dangling thick-outline stub detector (LINE + open LWPOLYLINE),
  sectioned metric-thread single-arrow callout detector, and Cross-View Orthographic Projection
  Alignment checks (长对正 / 高平齐 / 宽相等).
- Layer 1 PDF vector occlusion checks (PyMuPDF, works on BOTH TTF and SHX PDFSHX=1/2 PDFs!):
  line-through-digit (GB/T 4458.4 4.4.4), line-through-datum/view-letter, text-vs-text overlap,
  with zero-blindness guard.
- Assembly DRC (GB/T 4458.2 / 10609.2): 1-to-1 balloon-to-BOM bijection, BOM '材料' header check,
  balloon font-height > dim-height check, and non-crossing balloon leader intersection check.
"""

from __future__ import annotations

from _common import read_json as _read_json
import argparse
import json
import math
import re
from collections import Counter
from pathlib import Path

import fitz
from print_coverage import registration
from dimension_values import override_problem, endpoint_measurement, diameter_text
from drawing_io import (
    pdf_paths, read_sheet,
    blocks as parse_blocks,
    get_tag as get_tag,
    iter_pairs as iter_pairs,
    parse_dxf as parse_dxf,
    open_pdf,
)
import drawing_profile as dp
import sheet_normalize as sn
from typing import NamedTuple

GB_HEIGHTS = {2.5, 3.5, 5.0, 7.0, 10.0, 14.0, 20.0}

from gb_spec import PAPER_DIMS

BANNED_PATTERNS = [
    r"^(?:主|俯|左|右)视图?(?:\s*[\(（][^\)）]*[\)）])?$",
    r"坐标原点",
    r"与\s*P\d+\s*配装",
    r"静态关门",
    r"只读投影",
    r"展示用安装区",
    r"对\s*B\s*检验",
    r"对\s*D\s*检验",
    r"\bz[36]\b",
    r"轴颈极限",
    r"以本版\s*DWG",
    # GB/T 16675.2-2012: Counterbore/spotface callouts MUST use geometric symbols (⌴ / {\fgdt;v} & ↧ / {\fgdt;x}), NOT Chinese text!
    r"沉孔",
    r"锪平",
    # GB/T 4459.1-1995 & GB/T 193-2003: standard coarse metric threads (M3..M48) MUST omit pitch!
    # Case-insensitive with trailing-zero handling; (?![0-9.]) avoids matching bolt lengths like M16×20 or M16×50.
    r"(?i)(?<![A-Za-z0-9])M3[×x]0\.50*(?![0-9.])",
    r"(?i)(?<![A-Za-z0-9])M4[×x]0\.70*(?![0-9.])",
    r"(?i)(?<![A-Za-z0-9])M5[×x]0\.80*(?![0-9.])",
    r"(?i)(?<![A-Za-z0-9])M6[×x]1(?:\.0+)?(?![0-9.])",
    r"(?i)(?<![A-Za-z0-9])M8[×x]1\.250*(?![0-9.])",
    r"(?i)(?<![A-Za-z0-9])M10[×x]1\.50*(?![0-9.])",
    r"(?i)(?<![A-Za-z0-9])M12[×x]1\.750*(?![0-9.])",
    r"(?i)(?<![A-Za-z0-9])M14[×x]2(?:\.0+)?(?![0-9.])",
    r"(?i)(?<![A-Za-z0-9])M16[×x]2(?:\.0+)?(?![0-9.])",
    r"(?i)(?<![A-Za-z0-9])M18[×x]2\.50*(?![0-9.])",
    r"(?i)(?<![A-Za-z0-9])M20[×x]2\.50*(?![0-9.])",
    r"(?i)(?<![A-Za-z0-9])M22[×x]2\.50*(?![0-9.])",
    r"(?i)(?<![A-Za-z0-9])M24[×x]3(?:\.0+)?(?![0-9.])",
    r"(?i)(?<![A-Za-z0-9])M27[×x]3(?:\.0+)?(?![0-9.])",
    r"(?i)(?<![A-Za-z0-9])M30[×x]3\.50*(?![0-9.])",
    r"(?i)(?<![A-Za-z0-9])M33[×x]3\.50*(?![0-9.])",
    r"(?i)(?<![A-Za-z0-9])M36[×x]4(?:\.0+)?(?![0-9.])",
    r"(?i)(?<![A-Za-z0-9])M42[×x]4\.50*(?![0-9.])",
    r"(?i)(?<![A-Za-z0-9])M48[×x]5(?:\.0+)?(?![0-9.])",
]

WELD_PATTERNS = [r"焊脚", r"角焊", r"氩弧", r"拼焊", r"焊合", r"焊接", r"\bK[2-9]\b"]


def detect_paper(w_mm: float, h_mm: float) -> str | None:
    for name, (pw, ph, _, _) in PAPER_DIMS.items():
        if abs(w_mm - pw) <= 1.5 and abs(h_mm - ph) <= 1.5:
            return name
    return None


def _parse_int(raw, default: int | None = None) -> int | None:
    if raw is None:
        return default
    try:
        return int(str(raw).strip())
    except (ValueError, TypeError):
        return None


def _parse_float(raw, default: float | None = None) -> float | None:
    if raw is None:
        return default
    try:
        val = float(str(raw).strip())
    except (ValueError, TypeError):
        return None
    return val if math.isfinite(val) else None


def _is_hidden_or_paperspace(tags) -> bool:
    vis = _parse_int(get_tag(tags, 60, "0"), 0)
    ps = _parse_int(get_tag(tags, 67, "0"), 0)
    return bool(vis) or bool(ps)


def _font_matches_shx(raw_font: str, expected_stem: str) -> bool:
    if not raw_font:
        return False
    name = raw_font.strip().replace("\\", "/").rsplit("/", 1)[-1].lower()
    stem = expected_stem.lower()
    return name in (stem, f"{stem}.shx")


def _seg_hits_box(p1, p2, box) -> bool:
    x0, y0, x1, y1 = box
    if (
        max(p1[0], p2[0]) < x0
        or min(p1[0], p2[0]) > x1
        or max(p1[1], p2[1]) < y0
        or min(p1[1], p2[1]) > y1
    ):
        return False
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, p1[0] - x0), (dx, x1 - p1[0]), (-dy, p1[1] - y0), (dy, y1 - p1[1])):
        if abs(p) < 1e-9:
            if q < 0:
                return False
        else:
            r = q / p
            if p < 0:
                if r > t1:
                    return False
                t0 = max(t0, r)
            else:
                if r < t0:
                    return False
                t1 = min(t1, r)
    return t0 <= t1


def _segs_strictly_cross(a1, a2, b1, b2, eps: float = 0.25) -> bool:
    """Return True if open segments (a1,a2) and (b1,b2) strictly cross in their interiors."""
    # Ignore segments sharing an endpoint (e.g. leader meeting shelf or common leader spine)
    for pa in (a1, a2):
        for pb in (b1, b2):
            if math.hypot(pa[0] - pb[0], pa[1] - pb[1]) < eps:
                return False

    def cross(o, u, v):
        return (u[0] - o[0]) * (v[1] - o[1]) - (u[1] - o[1]) * (v[0] - o[0])

    d1 = cross(a1, a2, b1)
    d2 = cross(a1, a2, b2)
    d3 = cross(b1, b2, a1)
    d4 = cross(b1, b2, a2)
    return ((d1 > 1e-6 and d2 < -1e-6) or (d1 < -1e-6 and d2 > 1e-6)) and (
        (d3 > 1e-6 and d4 < -1e-6) or (d3 < -1e-6 and d4 > 1e-6)
    )


def _pt_seg_dist(p, a, b) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    l2 = dx * dx + dy * dy
    if l2 < 1e-12:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def _pt_arc_dist(p, c, r: float, a0_deg: float, a1_deg: float) -> float:
    ang = math.degrees(math.atan2(p[1] - c[1], p[0] - c[0])) % 360.0
    a0 = a0_deg % 360.0
    a1 = a1_deg % 360.0
    span = (a1 - a0) % 360.0
    rel = (ang - a0) % 360.0
    if rel <= span + 0.5 or span < 1e-3:
        return abs(math.hypot(p[0] - c[0], p[1] - c[1]) - r)
    p0 = (c[0] + r * math.cos(math.radians(a0)), c[1] + r * math.sin(math.radians(a0)))
    p1 = (c[0] + r * math.cos(math.radians(a1)), c[1] + r * math.sin(math.radians(a1)))
    return min(math.hypot(p[0] - p0[0], p[1] - p0[1]), math.hypot(p[0] - p1[0], p[1] - p1[1]))


class _PrintFacts(NamedTuple):
    w_mm: float
    h_mm: float
    paper: str
    pw: float
    ph: float
    margin_a: float
    margin_c: float
    is_a4: bool
    tb_x0: float
    tb_y1: float
    eff_mode: str
    bom_top_y: float
    pdf_text_items_audited: int
    tech_exclude_boxes: tuple[tuple[float, float, float, float], ...]
    pdf_occlusion_hits: tuple[tuple[str, float, float], ...]
    pdf_mode: str
    unclassified_strokes: int


def _sample_cubic_bezier(p0, p1, p2, p3, steps: int = 16):
    pts = []
    for i in range(steps + 1):
        t = i / steps
        u = 1.0 - t
        x = u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0]
        y = u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1]
        pts.append((x, y))
    return pts


def _audit_print(ents, expected_paper, issues, mode, pdf_doc, profile: dp.DrawingProfile):
    if len(pdf_doc) == 0:
        issues.append("PDF has 0 pages; expected a single-page sheet!")
        paper = "A4" if expected_paper == "auto" else expected_paper
        pw, ph, margin_a, margin_c = PAPER_DIMS[paper]
        is_a4 = paper in ("A4", "A4V")
        tb_x0 = pw - margin_c - 180.0
        tb_y1 = margin_c + (32.0 if is_a4 else 56.0)
        eff_mode = "part" if mode == "auto" else mode
        return _PrintFacts(
            0.0, 0.0, paper, pw, ph, margin_a, margin_c, is_a4, tb_x0, tb_y1, eff_mode, tb_y1, 0, (), (), "no_page", 0
        )
    if len(pdf_doc) > 1:
        issues.append(f"PDF must be a single-page sheet, got {len(pdf_doc)} pages!")
    page = pdf_doc[0]
    rect = page.rect
    w_mm = round(rect.width * 25.4 / 72.0, 2)
    h_mm = round(rect.height * 25.4 / 72.0, 2)

    detected_paper = detect_paper(w_mm, h_mm)
    if expected_paper == "auto":
        paper = detected_paper or "A4"
        if detected_paper is None:
            issues.append(
                f"PDF paper size {w_mm}x{h_mm} mm does not match any standard ISO A0-A4 size!"
            )
    else:
        paper = expected_paper
        exp_w, exp_h, _, _ = PAPER_DIMS[paper]
        if abs(w_mm - exp_w) > 1.5 or abs(h_mm - exp_h) > 1.5:
            issues.append(
                f"PDF paper size mismatch: got {w_mm}x{h_mm}, expected {exp_w}x{exp_h} ({paper})"
            )

    pw, ph, margin_a, margin_c = PAPER_DIMS[paper]
    is_a4 = paper in ("A4", "A4V")
    tb_w = float(profile.titleblock.get("width_mm", 180.0))
    tb_x0 = pw - margin_c - tb_w
    tb_y0 = margin_c
    tb_h = float(profile.titleblock.get("a4_height_mm", 32.0) if is_a4 else profile.titleblock.get("height_mm", 56.0))
    tb_y1 = tb_y0 + tb_h

    # Auto-detect part vs assembly mode (ignore invisible/paperspace entities)
    visible_ents = [e for e in ents if not _is_hidden_or_paperspace(e["tags"])]
    has_balloons = any(profile.entity_has_role(e, "balloon") for e in visible_ents)
    eff_mode = ("assembly" if has_balloons else "part") if mode == "auto" else mode

    # Pre-scan BOM top Y (thick vertical border on frame_thick role at x == tb_x0 above tb_y1)
    bom_top_y = tb_y1
    for e in visible_ents:
        if e["kind"] == "LINE" and profile.entity_has_role(e, "frame_thick"):
            x1 = _parse_float(get_tag(e["tags"], 10, 0), 0.0)
            y1 = _parse_float(get_tag(e["tags"], 20, 0), 0.0)
            x2 = _parse_float(get_tag(e["tags"], 11, 0), 0.0)
            y2 = _parse_float(get_tag(e["tags"], 21, 0), 0.0)
            if None in (x1, y1, x2, y2):
                continue
            if abs(x1 - tb_x0) < 0.5 and abs(x2 - tb_x0) < 0.5 and max(y1, y2) > tb_y1 + 5.0:
                bom_top_y = max(bom_top_y, y1, y2)

    # Pre-scan Technical Notes bounding region (MTEXT/TEXT starting with "技术要求" or "1.")
    tech_exclude_boxes: list[tuple[float, float, float, float]] = []
    for e in visible_ents:
        if e["kind"] in ("MTEXT", "TEXT") and profile.entity_has_role(e, "text_notes"):
            raw = "".join(v for c, v in e["tags"] if c in (3, 1))
            if "技术要求" in raw or ("1." in raw and ("\\P" in raw or "GB/T" in raw)):
                tx = _parse_float(get_tag(e["tags"], 10, 0), 0.0)
                ty = _parse_float(get_tag(e["tags"], 20, 0), 0.0)
                th = _parse_float(get_tag(e["tags"], 40, 3.5), 3.5) or 3.5
                w_box = _parse_float(get_tag(e["tags"], 41, 0), 0.0) or 90.0
                if None in (tx, ty):
                    continue
                n_lines = max(1, raw.count("\\P") + 1)
                h_est = min(65.0, max(12.0, n_lines * th * 1.9 + 6.0))
                tech_exclude_boxes.append(
                    (tx - 2.0, max(margin_c, ty - h_est), tx + w_box + 5.0, ty + max(6.0, th * 1.8))
                )

    # 1b. PDF Vector Digit-Occlusion & Text-Overlap Audit (GB/T 4458.4 Clause 4.4.4!)
    H_pt = rect.height
    pt2mm = 25.4 / 72.0
    pdf_segs = []
    pdf_curve_pts = []
    pdf_curve_obstacles: list[
        tuple[tuple[float, float, float, float], list[tuple[tuple[float, float], tuple[float, float]]]]
    ] = []
    rot = page.rotation_matrix
    for dr in pdf_paths(page):
        for it in dr["items"]:
            if it[0] == "l":
                a_pt, b_pt = it[1] * rot, it[2] * rot
                pdf_segs.append(
                    (
                        (a_pt.x * pt2mm, (H_pt - a_pt.y) * pt2mm),
                        (b_pt.x * pt2mm, (H_pt - b_pt.y) * pt2mm),
                    )
                )
            elif it[0] == "c":
                # Keep large geometric Bezier curves (arcs/circles) separate from raw glyph strokes:
                # small curves feed SHX glyph-bbox estimation; large curves are tested as full-curve
                # obstacles so tessellated micro-chords neither pollute glyph bboxes nor evade
                # external-crosser checks.
                cpts = [(q.x * pt2mm, (H_pt - q.y) * pt2mm) for q in (p * rot for p in it[1:5])]
                chord = math.hypot(cpts[3][0] - cpts[0][0], cpts[3][1] - cpts[0][1])
                ctrl_span = max(
                    math.hypot(cpts[1][0] - cpts[0][0], cpts[1][1] - cpts[0][1]),
                    math.hypot(cpts[2][0] - cpts[3][0], cpts[2][1] - cpts[3][1]),
                )
                if max(chord, ctrl_span) >= 2.0:
                    spts = _sample_cubic_bezier(*cpts, steps=16)
                    sxs = [p[0] for p in spts]
                    sys_ = [p[1] for p in spts]
                    cbbox = (min(sxs), min(sys_), max(sxs), max(sys_))
                    csegs = [(spts[ii], spts[ii + 1]) for ii in range(len(spts) - 1)]
                    pdf_curve_obstacles.append((cbbox, csegs))
                else:
                    pdf_curve_pts.append((cpts[0], cpts[3]))
            elif it[0] == "qu":
                q = it[1]
                corners = [p * rot for p in (q.ul, q.ur, q.lr, q.ll)]
                mm = [(p.x*pt2mm, (H_pt-p.y)*pt2mm) for p in corners]
                pdf_segs.extend(zip(mm, mm[1:] + mm[:1]))
            elif it[0] == "re":
                rr = it[1] * rot
                rpts = [
                    (rr.x0 * pt2mm, (H_pt - rr.y0) * pt2mm),
                    (rr.x1 * pt2mm, (H_pt - rr.y0) * pt2mm),
                    (rr.x1 * pt2mm, (H_pt - rr.y1) * pt2mm),
                    (rr.x0 * pt2mm, (H_pt - rr.y1) * pt2mm),
                ]
                for ii in range(4):
                    pdf_segs.append((rpts[ii], rpts[(ii + 1) % 4]))

    def _in_excluded_zone(x0, y0, x1, y1) -> bool:
        # Title block + BOM zone
        if x0 >= tb_x0 - 2.0 and y0 <= bom_top_y + 2.0:
            return True
        if is_a4 and y1 < tb_y1 + 2.0:
            return True
        for ex0, ey0, ex1, ey1 in tech_exclude_boxes:
            if x0 >= ex0 and x1 <= ex1 and y0 >= ey0 and y1 <= ey1:
                return True
        return False

    def _seg_is_external_crosser(sa, sb, sx0, sy0, sx1, sy1, pad: float = 0.8) -> bool:
        """True if segment extends outside the padded text bbox (excludes SHX glyph's own internal vector strokes!)."""
        px0, py0, px1, py1 = sx0 - pad, sy0 - pad, sx1 + pad, sy1 + pad
        a_in = px0 <= sa[0] <= px1 and py0 <= sa[1] <= py1
        b_in = px0 <= sb[0] <= px1 and py0 <= sb[1] <= py1
        return not (a_in and b_in)

    def _curve_is_external_crosser(cbbox, sx0, sy0, sx1, sy1, pad: float = 0.8) -> bool:
        """True if a sampled Bezier curve extends outside the padded text bbox."""
        cx0, cy0, cx1, cy1 = cbbox
        return not (cx0 >= sx0 - pad and cx1 <= sx1 + pad and cy0 >= sy0 - pad and cy1 <= sy1 + pad)

    pdf_digit_spans = []
    separated_runs = set()
    pdf_text_items_audited = 0
    seen_pdf_boxes = set()
    pdf_occlusion_hits: list[tuple[str, float, float]] = []

    def _audit_pdf_span(
        stxt: str,
        sx0: float,
        sy0: float,
        sx1: float,
        sy1: float,
        is_oblique: bool = False,
        obb_info=None,
        is_shx_vec: bool = False,
    ):
        nonlocal pdf_text_items_audited
        is_digit_span = any(ch.isdigit() for ch in stxt)
        is_datum_letter = len(stxt) == 1 and stxt in "ABCDEFGH"
        if not stxt or (not is_digit_span and not is_datum_letter):
            return
        if _in_excluded_zone(sx0, sy0, sx1, sy1):
            return
        cx, cy = 0.5 * (sx0 + sx1), 0.5 * (sy0 + sy1)
        signature = (stxt, round(cx, 2), round(cy, 2), round(sx1-sx0, 2), round(sy1-sy0, 2))
        if signature in seen_pdf_boxes:
            return
        seen_pdf_boxes.add(signature)
        pdf_text_items_audited += 1
        if is_digit_span:
            pdf_digit_spans.append((stxt, sx0, sy0, sx1, sy1))
        kind_lbl = (
            "Digit occlusion (GB/T 4458.4 4.4.4)"
            if is_digit_span
            else "Datum/view letter occlusion (GB/T 1182-2018)"
        )
        if is_oblique and obb_info is not None:
            ox, oy, ux, uy, vx, vy, obb = obb_info
            if obb[0] < obb[2] and obb[1] < obb[3]:
                hit = False
                for sa, sb in pdf_segs:
                    if is_shx_vec and not _seg_is_external_crosser(sa, sb, sx0, sy0, sx1, sy1):
                        continue
                    la = (
                        (sa[0] - ox) * ux + (sa[1] - oy) * uy,
                        (sa[0] - ox) * vx + (sa[1] - oy) * vy,
                    )
                    lb = (
                        (sb[0] - ox) * ux + (sb[1] - oy) * uy,
                        (sb[0] - ox) * vx + (sb[1] - oy) * vy,
                    )
                    if _seg_hits_box(la, lb, obb):
                        hit = True
                        break
                if not hit:
                    for cbbox, csegs in pdf_curve_obstacles:
                        if is_shx_vec and not _curve_is_external_crosser(cbbox, sx0, sy0, sx1, sy1):
                            continue
                        for sa, sb in csegs:
                            la = (
                                (sa[0] - ox) * ux + (sa[1] - oy) * uy,
                                (sa[0] - ox) * vx + (sa[1] - oy) * vy,
                            )
                            lb = (
                                (sb[0] - ox) * ux + (sb[1] - oy) * uy,
                                (sb[0] - ox) * vx + (sb[1] - oy) * vy,
                            )
                            if _seg_hits_box(la, lb, obb):
                                hit = True
                                break
                        if hit:
                            break
                if hit:
                    issues.append(
                        f"{kind_lbl}: Line crosses '{stxt}' at ({sx0:.1f},{sy0:.1f})-({sx1:.1f},{sy1:.1f})!"
                    )
                    pdf_occlusion_hits.append((stxt, cx, cy))
            return
        sw, sh = sx1 - sx0, sy1 - sy0
        ins_x = min(0.55, sw * 0.22)
        ins_y = min(0.55, sh * 0.22) if is_digit_span else min(0.85, sh * 0.26)
        inner = (sx0 + ins_x, sy0 + ins_y, sx1 - ins_x, sy1 - ins_y)
        if inner[0] < inner[2] and inner[1] < inner[3]:
            hit = False
            for sa, sb in pdf_segs:
                if is_shx_vec and not _seg_is_external_crosser(sa, sb, sx0, sy0, sx1, sy1):
                    continue
                if _seg_hits_box(sa, sb, inner):
                    hit = True
                    break
            if not hit:
                for cbbox, csegs in pdf_curve_obstacles:
                    if (
                        cbbox[2] < inner[0]
                        or cbbox[0] > inner[2]
                        or cbbox[3] < inner[1]
                        or cbbox[1] > inner[3]
                    ):
                        continue
                    if is_shx_vec and not _curve_is_external_crosser(cbbox, sx0, sy0, sx1, sy1):
                        continue
                    if any(_seg_hits_box(sa, sb, inner) for sa, sb in csegs):
                        hit = True
                        break
            if hit:
                issues.append(
                    f"{kind_lbl}: Line crosses '{stxt}' at ({sx0:.1f},{sy0:.1f})-({sx1:.1f},{sy1:.1f})!"
                )
                pdf_occlusion_hits.append((stxt, cx, cy))

    # Source 1: Embedded PDF text blocks (TTF fonts & AutoCAD PDFSHX=2 invisible searchable SHX text!)
    for blk in page.get_text("dict")["blocks"]:
        if blk["type"] != 0:
            continue
        for ln in blk["lines"]:
            ldir = ln.get("dir", (1.0, 0.0))
            is_oblique = abs(ldir[0]) > 0.08 and abs(ldir[1]) > 0.08
            first_digit = len(pdf_digit_spans)
            for sp in ln["spans"]:
                stxt = sp["text"].strip()
                box = fitz.Rect(sp["bbox"]) * rot
                sx0, sy0 = box.x0 * pt2mm, (H_pt - box.y1) * pt2mm
                sx1, sy1 = box.x1 * pt2mm, (H_pt - box.y0) * pt2mm
                obb_info = None
                if is_oblique:
                    origin = fitz.Point(sp["origin"]) * rot
                    ox, oy = origin.x * pt2mm, (H_pt - origin.y) * pt2mm
                    direction = fitz.Point(ldir) * rot - fitz.Point(0, 0) * rot
                    ux, uy = direction.x, -direction.y
                    ul = math.hypot(ux, uy) or 1.0
                    ux, uy = ux / ul, uy / ul
                    vx, vy = -uy, ux
                    th_mm = sp["size"] * pt2mm
                    tw_mm = max(th_mm * 0.6, math.hypot(sx1 - sx0, sy1 - sy0) - th_mm * 0.8)
                    obb = (0.55, 0.55, max(0.6, tw_mm - 0.55), max(0.6, th_mm * 0.78 - 0.35))
                    obb_info = (ox, oy, ux, uy, vx, vy, obb)
                # Detect invisible SHX text (PDFSHX=2 uses rendering mode 3 / alpha==0 over SHX strokes in pdf_segs)
                is_shx_span = (
                    sp.get("alpha", 255) == 0
                    or (sp.get("flags", 0) == 0 and "shx" in str(sp.get("font", "")).lower())
                    or ("acad" in str(sp.get("font", "")).lower())
                )
                _audit_pdf_span(
                    stxt,
                    sx0,
                    sy0,
                    sx1,
                    sy1,
                    is_oblique=is_oblique,
                    obb_info=obb_info,
                    is_shx_vec=is_shx_span,
                )
            if is_oblique and len(pdf_digit_spans)==first_digit+2 and len(ln["spans"])==3:
                # A mixed-font quantity and value share one baseline. Their
                # axis-aligned boxes may overlap despite a separating strip.
                from round_print import separated
                if separated(ln):
                    separated_runs.add((first_digit,first_digit+1))

    # Source 2: AutoCAD SHX text annotations (PDFSHX=1/2) — compute exact ink-tight glyph bbox from internal strokes!
    for annot in page.annots() or []:
        stxt = str((annot.info or {}).get("content", "")).strip()
        if not stxt:
            continue
        ar = annot.rect * rot
        ax0, ay0 = ar.x0 * pt2mm, (H_pt - ar.y1) * pt2mm
        ax1, ay1 = ar.x1 * pt2mm, (H_pt - ar.y0) * pt2mm
        aw, ah = ax1 - ax0, ay1 - ay0
        max_glyph_seg = max(aw, ah) - 0.4
        ink_xs, ink_ys = [], []
        for sa, sb in pdf_segs:
            if (
                ax0 + 0.15 <= sa[0] <= ax1 - 0.15
                and ay0 + 0.15 <= sa[1] <= ay1 - 0.15
                and ax0 + 0.15 <= sb[0] <= ax1 - 0.15
                and ay0 + 0.15 <= sb[1] <= ay1 - 0.15
            ):
                if math.hypot(sb[0] - sa[0], sb[1] - sa[1]) <= max_glyph_seg:
                    ink_xs.extend((sa[0], sb[0]))
                    ink_ys.extend((sa[1], sb[1]))
        for ca, cb in pdf_curve_pts:
            if (
                ax0 + 0.15 <= ca[0] <= ax1 - 0.15
                and ay0 + 0.15 <= ca[1] <= ay1 - 0.15
                and ax0 + 0.15 <= cb[0] <= ax1 - 0.15
                and ay0 + 0.15 <= cb[1] <= ay1 - 0.15
            ):
                ink_xs.extend((ca[0], cb[0]))
                ink_ys.extend((ca[1], cb[1]))
        if len(ink_xs) >= 4:
            sx0, sy0, sx1, sy1 = min(ink_xs), min(ink_ys), max(ink_xs), max(ink_ys)
        else:
            pad_a = 1.1
            sx0, sy0, sx1, sy1 = ax0 + pad_a, ay0 + pad_a, ax1 - pad_a, ay1 - pad_a
        _audit_pdf_span(stxt, sx0, sy0, sx1, sy1, is_shx_vec=True)

    # Check text-vs-text overlap between unrelated rendered digit spans
    for i in range(len(pdf_digit_spans)):
        t1, a0, b0, a1, b1 = pdf_digit_spans[i]
        for j in range(i + 1, len(pdf_digit_spans)):
            if (i,j) in separated_runs:
                continue
            t2, c0, d0, c1, d1 = pdf_digit_spans[j]
            ox0, oy0 = max(a0 + 0.35, c0 + 0.35), max(b0 + 0.35, d0 + 0.35)
            ox1, oy1 = min(a1 - 0.35, c1 - 0.35), min(b1 - 0.35, d1 - 0.35)
            if ox0 < ox1 and oy0 < oy1 and (ox1 - ox0) * (oy1 - oy0) > 0.4:
                if min(b1 - b0, d1 - d0) < 2.3 and (
                    t1.startswith(("+", "-", "0")) or t2.startswith(("+", "-", "0"))
                ):
                    continue
                issues.append(
                    f"Text overlap: '{t1}' overlaps '{t2}' at ({ox0:.1f},{oy0:.1f})-({ox1:.1f},{oy1:.1f})!"
                )
    _, pdf_mode, _, unclassified_strokes = dp.pdf_vectors(page, profile)
    return _PrintFacts(
        w_mm,
        h_mm,
        paper,
        pw,
        ph,
        margin_a,
        margin_c,
        is_a4,
        tb_x0,
        tb_y1,
        eff_mode,
        bom_top_y,
        pdf_text_items_audited,
        tuple(tech_exclude_boxes),
        tuple(pdf_occlusion_hits),
        pdf_mode,
        unclassified_strokes,
    )


def _check_datum_and_style(
    bad_heights,
    bad_lw_layers,
    bad_text_styles,
    banned_hits,
    border_overflows,
    cn_under_min,
    datum_solids,
    explicit_lw_count,
    gdt_lines,
    is_a4,
    issues,
    profile: dp.DrawingProfile,
    tables,
    tb_bom_invasions,
    weld_hits,
):
    # Verify datum triangle apex-to-stem connectivity
    datum_check = []
    lines_only = [x["line"] for x in gdt_lines if "line" in x]
    for ds in datum_solids:
        p1, p2, p3 = ds["pts"]
        touch = []
        for pt in (p1, p2, p3):
            hit = any(
                min(math.hypot(pt[0] - a[0], pt[1] - a[1]), math.hypot(pt[0] - b[0], pt[1] - b[1]))
                < 0.3
                for a, b in lines_only
            )
            touch.append(hit)
        datum_check.append(
            {
                "sides": ds["sides"],
                "apex_touches_stem": touch[2],
                "base_free": (not touch[0] and not touch[1]),
            }
        )
        if not touch[2]:
            issues.append(f"Datum triangle apex does not connect to stem line: {ds['pts']}")

    arrows_only = [x for x in gdt_lines if "ang" in x]

    # Check Style table for GB_FS width factor
    gb_fs_info = None
    for obj in tables["STYLE"]:
        t = obj["tags"]
        if get_tag(t, 2, "") == "GB_FS":
            wf = _parse_float(get_tag(t, 41, "1.0"))
            gb_fs_info = {
                "font": get_tag(t, 3, ""),
                "bigfont": get_tag(t, 4, ""),
                "wf": round(wf, 3) if wf is not None else None,
                "xdata": [v for c, v in t if c == 1000],
            }
            if profile.strict_gb_style:
                if wf is None:
                    issues.append("Malformed/non-finite GB_FS WidthFactor (group 41)!")
                elif not (0.685 <= wf <= 0.722):
                    issues.append(
                        f"GB/T 14691-1993: GB_FS WidthFactor={wf:.3f} outside long-FangSong range [0.70, 0.707]!"
                    )

    if bad_text_styles:
        for st, cnt in sorted(bad_text_styles.items()):
            lbl = "Non-GB_FS text style used" if profile.strict_gb_style else "Disallowed text style used"
            suffix = f" ({cnt} entities)" if cnt > 1 else ""
            issues.append(f"{lbl}: {st}{suffix}")
    if explicit_lw_count > 0 and profile.strict_2to1_lineweight:
        issues.append(f"Found {explicit_lw_count} entities with explicit non-ByLayer lineweight!")
    if bad_lw_layers and profile.strict_2to1_lineweight:
        issues.append(f"Non-2:1 lineweight layers used: {sorted(bad_lw_layers)}")
    if bad_heights:
        issues.append(f"Non-GB text heights found: {dict(bad_heights)}")
    if cn_under_min:
        issues.append(
            f"Chinese text below minimum GB height ({'2.5' if is_a4 else '3.5'} mm): {cn_under_min}"
        )
    if banned_hits:
        issues.append(f"Banned colloquial/redundant/coarse-pitch text hits: {banned_hits}")
    if weld_hits:
        issues.append(f"Welded-assembly text/symbol found in monolithic part drawing: {weld_hits}")
    if border_overflows:
        issues.append(
            f"Inner-frame border overflow ({len(border_overflows)} entities): {border_overflows[:5]}"
        )
    if tb_bom_invasions:
        issues.append(
            f"Title-Block/BOM zone invasion ({len(tb_bom_invasions)} entities overlap TB/BOM): {tb_bom_invasions[:5]}"
        )
    return datum_check, arrows_only, gb_fs_info


def _check_contour_ends(
    center_segs,
    dims,
    issues,
    pdf_text_items_audited,
    thick_arcs,
    thick_circles,
    thick_lines,
    thick_open_poly_ends,
    thick_poly_segs,
    thin_break_segs,
    contour_label: str = "01_粗实线_轮廓",
    clipped_ends=(),
):
    # Topology Check 1: Dangling thick-outline endpoints / protruding contour stubs on 01_粗实线_轮廓 (LINE + open LWPOLYLINE)
    def _min_contour_dist(
        ep, skip_line_idx: int | None = None, skip_poly_idx: int | None = None
    ) -> float:
        min_d = 1e9
        for jdx, (qa, qb) in enumerate(thick_lines):
            if jdx == skip_line_idx:
                continue
            d = _pt_seg_dist(ep, qa, qb)
            if d < min_d:
                min_d = d
        if min_d > 0.25:
            for jdx, (qa, qb) in enumerate(thick_poly_segs):
                if jdx == skip_poly_idx:
                    continue
                d = _pt_seg_dist(ep, qa, qb)
                if d < min_d:
                    min_d = d
        if min_d > 0.25:
            for ac, ar, aa0, aa1 in thick_arcs:
                d = _pt_arc_dist(ep, ac, ar, aa0, aa1)
                if d < min_d:
                    min_d = d
        if min_d > 0.25:
            for cc, cr in thick_circles:
                d = abs(math.hypot(ep[0] - cc[0], ep[1] - cc[1]) - cr)
                if d < min_d:
                    min_d = d
        if min_d > 0.25:
            # Half-section & partial/detail views validly terminate thick lines on centerlines or wavy break lines
            for ca, cb in center_segs:
                d = _pt_seg_dist(ep, ca, cb)
                if d < min_d:
                    min_d = d
        if min_d > 0.25:
            for wa, wb in thin_break_segs:
                d = _pt_seg_dist(ep, wa, wb)
                if d < min_d:
                    min_d = d
        return min_d

    for idx, (pa, pb) in enumerate(thick_lines):
        if math.hypot(pb[0] - pa[0], pb[1] - pa[1]) <= 6.5:
            continue
        for end, ep in enumerate((pa, pb)):
            if (idx, end) in clipped_ends:
                continue
            min_d = _min_contour_dist(ep, skip_line_idx=idx)
            if min_d > 0.25:
                issues.append(
                    f"Contour overshoot/dangling stub on {contour_label}: free endpoint ({ep[0]:.2f}, {ep[1]:.2f}) "
                    f"is {min_d:.2f} mm away from any mating contour (use line_circle_y / tangent_to_circle)!"
                )
    for ep, poly_seg_idx in thick_open_poly_ends:
        min_d = _min_contour_dist(ep, skip_poly_idx=poly_seg_idx)
        if min_d > 0.25:
            issues.append(
                f"Open polyline dangling stub on {contour_label}: free endpoint ({ep[0]:.2f}, {ep[1]:.2f}) "
                f"is {min_d:.2f} mm away from any mating contour!"
            )

    # Zero-blindness guard for PDF text occlusion audit (catches SHX/TTF extraction regression!)
    if dims > 0 and pdf_text_items_audited == 0:
        issues.append(
            "PDF text occlusion audit blind: 0 digit/letter items extracted from PDF (set PDFSHX=2 or check font export)!"
        )


def _check_view_alignment(issues, thick_bboxes):
    # Topology Check 3: Cross-View Orthographic Projection Alignment (三视图 长对正 / 高平齐 / 宽相等)
    view_clusters: list[list[float]] = []
    pad_cl = 8.0
    for bb in thick_bboxes:
        x0, y0, x1, y1 = bb
        merged = [x0, y0, x1, y1]
        remaining = []
        for vc in view_clusters:
            if not (
                merged[2] + pad_cl < vc[0]
                or merged[0] - pad_cl > vc[2]
                or merged[3] + pad_cl < vc[1]
                or merged[1] - pad_cl > vc[3]
            ):
                merged = [
                    min(merged[0], vc[0]),
                    min(merged[1], vc[1]),
                    max(merged[2], vc[2]),
                    max(merged[3], vc[3]),
                ]
            else:
                remaining.append(vc)
        remaining.append(merged)
        view_clusters = remaining
    # Absorb small detached section islands (e.g. cut apart by a through-hole) into their
    # unique neighboring substantial view when lying strictly inside its orthographic band.
    substantial = [list(vc) for vc in view_clusters if max(vc[2] - vc[0], vc[3] - vc[1]) >= 25.0]
    islands = [vc for vc in view_clusters if 2.0 <= max(vc[2] - vc[0], vc[3] - vc[1]) < 25.0]
    for _ in range(3):
        changed = False
        remaining_islands = []
        for isl in islands:
            ix0, iy0, ix1, iy1 = isl
            best_idx = None
            best_gap = 22.0
            for idx, v in enumerate(substantial):
                vx0, vy0, vx1, vy1 = v
                in_y_band = iy0 >= vy0 - 0.5 and iy1 <= vy1 + 0.5
                in_x_band = ix0 >= vx0 - 0.5 and ix1 <= vx1 + 0.5
                gap = None
                if in_y_band:
                    gx = max(0.0, vx0 - ix1, ix0 - vx1)
                    if gx <= 22.0:
                        # Do not absorb if another substantial view sits closer in the same Y band
                        other_closer = any(
                            j != idx
                            and iy0 >= ov[1] - 0.5
                            and iy1 <= ov[3] + 0.5
                            and max(0.0, ov[0] - ix1, ix0 - ov[2]) <= gx + 1.0
                            for j, ov in enumerate(substantial)
                        )
                        if not other_closer:
                            gap = gx
                if gap is None and in_x_band:
                    gy = max(0.0, vy0 - iy1, iy0 - vy1)
                    if gy <= 22.0:
                        other_closer = any(
                            j != idx
                            and ix0 >= ov[0] - 0.5
                            and ix1 <= ov[2] + 0.5
                            and max(0.0, ov[1] - iy1, iy0 - ov[3]) <= gy + 1.0
                            for j, ov in enumerate(substantial)
                        )
                        if not other_closer:
                            gap = gy
                if gap is not None and gap < best_gap:
                    best_gap = gap
                    best_idx = idx
            if best_idx is not None:
                v = substantial[best_idx]
                v[0] = min(v[0], ix0)
                v[1] = min(v[1], iy0)
                v[2] = max(v[2], ix1)
                v[3] = max(v[3], iy1)
                changed = True
            else:
                remaining_islands.append(isl)
        islands = remaining_islands
        if not changed:
            break
    views = [tuple(round(v, 2) for v in vc) for vc in substantial]
    proj_checks = []
    horiz_pairs: dict[int, list[int]] = {}
    vert_pairs: dict[int, list[int]] = {}
    for i in range(len(views)):
        for j in range(i + 1, len(views)):
            a, b = views[i], views[j]
            # Horizontally aligned pair (Front + Left): overlapping Y (>70% of min height), separated in X
            y_ov = min(a[3], b[3]) - max(a[1], b[1])
            min_h = min(a[3] - a[1], b[3] - b[1])
            if min_h > 15.0 and y_ov > 0.70 * min_h and (a[2] < b[0] or b[2] < a[0]):
                dy_bot = abs(a[1] - b[1])
                dy_top = abs(a[3] - b[3])
                # Only assert exact alignment when both views have similar total height (not a small removed section/detail)
                if abs((a[3] - a[1]) - (b[3] - b[1])) < 5.0:
                    proj_checks.append(
                        {
                            "pair": "Front-Left (高平齐)",
                            "dy_bot": round(dy_bot, 2),
                            "dy_top": round(dy_top, 2),
                            "boxes": [list(a), list(b)],
                        }
                    )
                    left_idx, right_idx = (i, j) if a[2] < b[0] else (j, i)
                    horiz_pairs.setdefault(left_idx, []).append(right_idx)
                    if dy_bot > 0.30 or dy_top > 0.30:
                        issues.append(
                            f"Projection alignment error (高平齐): Front/Left views misaligned by dy_bot={dy_bot:.2f} mm, dy_top={dy_top:.2f} mm!"
                        )
            # Vertically aligned pair (Front + Top): overlapping X (>70% of min width), separated in Y
            x_ov = min(a[2], b[2]) - max(a[0], b[0])
            min_w = min(a[2] - a[0], b[2] - b[0])
            if min_w > 15.0 and x_ov > 0.70 * min_w and (a[3] < b[1] or b[3] < a[1]):
                dx_l = abs(a[0] - b[0])
                dx_r = abs(a[2] - b[2])
                if abs((a[2] - a[0]) - (b[2] - b[0])) < 5.0:
                    proj_checks.append(
                        {
                            "pair": "Front-Top (长对正)",
                            "dx_left": round(dx_l, 2),
                            "dx_right": round(dx_r, 2),
                            "boxes": [list(a), list(b)],
                        }
                    )
                    front_idx, top_idx = (i, j) if a[1] > b[3] else (j, i)
                    vert_pairs.setdefault(front_idx, []).append(top_idx)
                    if dx_l > 0.30 or dx_r > 0.30:
                        issues.append(
                            f"Projection alignment error (长对正): Front/Top views misaligned by dx_left={dx_l:.2f} mm, dx_right={dx_r:.2f} mm!"
                        )
    # Depth equality check (宽相等): Top view height vs Left view width anchored on the same Front view
    for f_idx in sorted(set(horiz_pairs) & set(vert_pairs)):
        for l_idx in horiz_pairs[f_idx]:
            for t_idx in vert_pairs[f_idx]:
                top_box = views[t_idx]
                left_box = views[l_idx]
                top_depth = top_box[3] - top_box[1]
                left_depth = left_box[2] - left_box[0]
                d_depth = abs(top_depth - left_depth)
                if top_depth > 15.0 and left_depth > 15.0 and d_depth < 5.0:
                    proj_checks.append(
                        {
                            "pair": "Top-Left (宽相等)",
                            "top_depth": round(top_depth, 2),
                            "left_depth": round(left_depth, 2),
                            "diff": round(d_depth, 2),
                            "boxes": [list(top_box), list(left_box)],
                        }
                    )
                    if d_depth > 0.30:
                        issues.append(
                            f"Projection alignment error (宽相等): Top depth ({top_depth:.2f} mm) vs Left width ({left_depth:.2f} mm) differ by {d_depth:.2f} mm!"
                        )
    # Do not silently drop one axis of an otherwise matching three-view L.
    if len(views) == 3 and len(proj_checks) < 3:
        for front in views:
            for top in views:
                if top[3] >= front[1] or max(abs(top[i]-front[i]) for i in (0, 2)) > .3:
                    continue
                side = next(box for box in views if box not in (front, top))
                if side[0] <= front[2]:
                    continue
                delta = [abs(front[i]-side[i]) for i in (1, 3)]
                depth = abs((top[3]-top[1]) - (side[2]-side[0]))
                if min(delta) <= .3 and max(delta) >= 5 and depth > .3:
                    issues.append("PROJECTION_UNVERIFIED: inconsistent three-view extents; check detail scale")
    return views, proj_checks


def _check_thread_and_masks(
    caxa_compat,
    dim_arrows,
    dim_leader_segs,
    dim_styles_used,
    dimstyle_txsty,
    f_big,
    f_primary,
    gb_fs_handle,
    gb_fs_is_shx,
    issues,
    metric_thread_callouts,
    opaque_disks,
    profile: dp.DrawingProfile,
    small_circles,
    thick_circles,
    thick_lines,
    thick_poly_segs,
):
    # Topology Check 2: Metric thread (M*) single-arrow callout on section/profile view (GB/T 4459.1-1995)
    for mtxt, (mx, my) in metric_thread_callouts:
        # Find nearest horizontal callout shelf and its connected oblique leader tip
        near_shelves = [
            (a, b)
            for a, b in dim_leader_segs
            if abs(a[1] - b[1]) < 0.2
            and min(a[0], b[0]) - 2.0 <= mx <= max(a[0], b[0]) + 2.0
            and abs(my - a[1]) < 8.0
        ]
        for sa, sb in near_shelves:
            for la, lb in dim_leader_segs:
                if abs(la[1] - lb[1]) < 0.2:
                    continue
                tip = None
                if (
                    math.hypot(la[0] - sa[0], la[1] - sa[1]) < 0.3
                    or math.hypot(la[0] - sb[0], la[1] - sb[1]) < 0.3
                ):
                    tip = lb
                elif (
                    math.hypot(lb[0] - sa[0], lb[1] - sa[1]) < 0.3
                    or math.hypot(lb[0] - sb[0], lb[1] - sb[1]) < 0.3
                ):
                    tip = la
                if tip is not None:
                    on_circle = any(
                        abs(math.hypot(tip[0] - cc[0], tip[1] - cc[1]) - cr) < 0.8
                        for cc, cr in thick_circles
                    )
                    if not on_circle:
                        issues.append(
                            f"GB/T 4459.1-1995: Metric thread '{mtxt}' uses single-arrow callout to ({tip[0]:.1f}, {tip[1]:.1f}) "
                            f"on non-circular view — use double-arrow major-diameter linear dim (dim_thread_section)!"
                        )
                    break

    # A disk is an explicit depth assertion by the designer, never inferred
    # from a CIRCLE (which may equally well represent a through hole).
    masks = list(opaque_disks)
    for cx, cy, radius in masks:
        if not all(math.isfinite(v) for v in (cx, cy, radius)) or radius <= 0.05:
            raise ValueError("Invalid opaque disk")
        if not any(
            math.dist((cx, cy), pt) < 0.02 and abs(r - radius) < 0.02 for pt, r in thick_circles
        ):
            issues.append(f"Missing opaque foreground circle at {(cx, cy)} R{radius}")
        for u, v in thick_lines + thick_poly_segs:
            if _pt_seg_dist((cx, cy), u, v) < radius - 0.05:
                issues.append(
                    f"Occlusion: thick segment {u} -> {v} inside opaque disk {(cx, cy)} R{radius}"
                )
    if caxa_compat and (
        not gb_fs_is_shx
        or not _font_matches_shx(f_primary, "gbenor")
        or not _font_matches_shx(f_big, "gbcbig")
    ):
        issues.append(
            "CAXA compatibility (--caxa-compat): GB_FS missing or not using GB/T SHX pair (gbenor.shx + gbcbig.shx); "
            "switch GBDrawing(..., font_profile='gbt_shx') for consistent %%c diameter rendering in AutoCAD & CAXA!"
        )
    if profile.strict_gb_style and gb_fs_handle and dim_styles_used:
        for ds_nm in sorted(dim_styles_used):
            txh = dimstyle_txsty.get(ds_nm, "")
            if txh != gb_fs_handle:
                issues.append(
                    f"Dimension font mismatch: DIMENSION uses DimStyle '{ds_nm}' whose DIMTXSTY handle '{txh}' != GB_FS handle '{gb_fs_handle}' (missing or inconsistent text style)!"
                )

    for ax, ay in dim_arrows:
        for cx, cy, rc in small_circles:
            if math.hypot(ax - cx, ay - cy) < 0.72 * rc:
                issues.append(
                    f"Arrowhead at ({ax:.2f}, {ay:.2f}) pierces inside circle ({cx:.2f}, {cy:.2f}, r={rc:.2f}) — must stop at circumference (GB/T 4458.4 / 16675.2)!"
                )
    return masks


def _check_line_roughness_hooks(rough_lines, issues):
    """Detect GB/T 131-2006 non-canonical 60-degree V-hooks drawn as individual LINE segments."""
    if len(rough_lines) < 2:
        return
    segs = []
    for a, b in rough_lines:
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        if 1.2 <= L <= 18.0:
            segs.append((a, b, L))
    seen_tips: list[tuple[float, float]] = []

    def _close(p, q, tol=0.18) -> bool:
        return math.hypot(p[0] - q[0], p[1] - q[1]) <= tol

    for i in range(len(segs)):
        a1, a2, la = segs[i]
        for j in range(i + 1, len(segs)):
            b1, b2, lb = segs[j]
            tip = oa = ob = None
            if _close(a1, b1):
                tip, oa, ob = a1, a2, b2
            elif _close(a1, b2):
                tip, oa, ob = a1, a2, b1
            elif _close(a2, b1):
                tip, oa, ob = a2, a1, b2
            elif _close(a2, b2):
                tip, oa, ob = a2, a1, b1
            if tip is None:
                continue
            lo_len, hi_len = (la, lb) if la <= lb else (lb, la)
            p_short, p_long = (oa, ob) if la <= lb else (ob, oa)
            if not (1.4 <= lo_len <= 7.0 and 1.6 <= hi_len / lo_len <= 3.1):
                continue
            vs = (p_short[0] - tip[0], p_short[1] - tip[1])
            vl = (p_long[0] - tip[0], p_long[1] - tip[1])
            cos_a = max(-1.0, min(1.0, (vs[0] * vl[0] + vs[1] * vl[1]) / (lo_len * hi_len)))
            ang_deg = math.degrees(math.acos(cos_a))
            if not (50.0 <= ang_deg <= 70.0):
                continue
            if any(math.hypot(tip[0] - st[0], tip[1] - st[1]) < 0.6 for st in seen_tips):
                continue
            seen_tips.append(tip)
            # Check connected shelf segment at p_long if any
            shelf_dirs = []
            for k, (c1, c2, lc) in enumerate(segs):
                if k in (i, j) or lc < 2.0:
                    continue
                if _close(c1, p_long):
                    shelf_dirs.append((c2[0] - p_long[0], c2[1] - p_long[1]))
                elif _close(c2, p_long):
                    shelf_dirs.append((c1[0] - p_long[0], c1[1] - p_long[1]))
            is_canon_0 = (vs[0] < -0.2 and vs[1] > 0.2 and vl[0] > 0.2 and vl[1] > 0.2)
            if is_canon_0 and shelf_dirs:
                # Top canonical shelf must run right (+X), horizontal
                is_canon_0 = any(dx > 1.5 and abs(dy) < 0.4 for dx, dy in shelf_dirs)
            is_canon_90 = (vs[0] < -0.2 and vs[1] < -0.2 and vl[0] < -0.2 and vl[1] > 0.2)
            if is_canon_90 and shelf_dirs:
                # Left (+90 deg) canonical shelf must run vertically up (+Y), not horizontally left
                is_canon_90 = any(dy > 1.5 and abs(dx) < 0.4 for dx, dy in shelf_dirs)
            if not (is_canon_0 or is_canon_90):
                issues.append(
                    f"GB/T 131-2006 non-canonical (mirrored/inverted/misoriented) roughness symbol at tip ({tip[0]:.1f}, {tip[1]:.1f})!"
                )


def _check_annotation_spacing(
    all_arrows, callout_text_boxes, center_segs, dim_leader_segs, gdt_boxes, issues, rough_boxes
):
    # Spatial Micro-Collision Checks
    # Include standalone datum boxes. Adjacent cells touch but must not overlap.
    for idx, (bx0, by0, bx1, by1) in enumerate(gdt_boxes):
        for ox0, oy0, ox1, oy1 in gdt_boxes[:idx]:
            if min(ox1, bx1) - max(ox0, bx0) > 0.05 and min(oy1, by1) - max(oy0, by0) > 0.05:
                issues.append(
                    f"Overlapping GD&T/datum cells at ({bx0:.2f},{by0:.2f}) and ({ox0:.2f},{oy0:.2f})"
                )
        inner = (bx0 + 0.5, by0 + 0.5, bx1 - 0.5, by1 - 0.5)
        if inner[0] < inner[2] and inner[1] < inner[3]:
            for s1, s2 in center_segs:
                if _seg_hits_box(s1, s2, inner):
                    issues.append(
                        f"Layout collision: Centerline crosses GD&T frame cell ({bx0:.1f},{by0:.1f})-({bx1:.1f},{by1:.1f})!"
                    )
                    break

            for s1, s2 in dim_leader_segs:
                if _seg_hits_box(s1, s2, inner):
                    issues.append(
                        f"Dimension segment crosses GD&T/datum cell at ({bx0:.2f},{by0:.2f})"
                    )
                    break

    for rx0, ry0, rx1, ry1, rlbl in rough_boxes:
        inner = (rx0 + 0.4, ry0 + 0.4, rx1 - 0.4, ry1 - 0.4)
        if inner[0] < inner[2] and inner[1] < inner[3]:
            for s1, s2 in center_segs:
                if _seg_hits_box(s1, s2, inner):
                    issues.append(
                        f"Layout collision: Centerline crosses roughness '{rlbl}' at ({rx0:.1f},{ry0:.1f})-({rx1:.1f},{ry1:.1f})!"
                    )
                    break

    for role_a, (ax, ay) in all_arrows:
        if role_a == "gdt_datum":
            for cx0, cy0, cx1, cy1, clbl in callout_text_boxes:
                if cx0 <= ax <= cx1 and cy0 <= ay <= cy1:
                    issues.append(
                        f"Layout collision: GD&T arrow at ({ax:.1f},{ay:.1f}) overlaps callout text '{clbl}'!"
                    )

    for i in range(len(all_arrows)):
        ly1, p1 = all_arrows[i]
        for j in range(i + 1, len(all_arrows)):
            ly2, p2 = all_arrows[j]
            if ly1 != ly2 and math.hypot(p1[0] - p2[0], p1[1] - p2[1]) < 2.2:
                issues.append(
                    f"Layout collision: Arrowheads too close ({ly1} @ {p1[0]:.1f},{p1[1]:.1f} vs {ly2} @ {p2[0]:.1f},{p2[1]:.1f})!"
                )


def _check_title_and_bom(
    balloon_heights,
    balloon_items,
    balloon_leaders,
    bom_has_material_col,
    bom_items,
    eff_mode,
    frame_boxes,
    is_a4,
    issues,
    profile: dp.DrawingProfile,
):
    # Title block verification (GB/T 10609.1)
    tb_w = float(profile.titleblock.get("width_mm", 180.0))
    tb_h = float(profile.titleblock.get("height_mm", 56.0))
    tb_a4_h = float(profile.titleblock.get("a4_height_mm", 32.0))
    valid_tb = any(abs(w - tb_w) < 0.5 and abs(h - tb_h) < 0.5 for _, _, w, h in frame_boxes) or (
        is_a4 and any(abs(w - tb_w) < 0.5 and abs(h - tb_a4_h) < 0.5 for _, _, w, h in frame_boxes)
    )
    if not valid_tb:
        issues.append(
            f"GB/T 10609.1 standard ({tb_w:g}x{tb_h:g}) or A4 simplified ({tb_w:g}x{tb_a4_h:g}) thick title block border not found! Got boxes: {frame_boxes}"
        )

    # Assembly-Specific DRC (GB/T 4458.2-2003 & GB/T 10609.2-2009)
    assembly_drc = None
    if eff_mode == "assembly":
        min_balloon_h = 3.5 if is_a4 else 5.0
        bad_balloon_h = [bh for bh in balloon_heights if bh < min_balloon_h - 0.05]
        if bad_balloon_h:
            issues.append(
                f"Assembly DRC (GB/T 4458.2): Item balloon height must be >= {min_balloon_h} mm (1-2 grades > dim height), got {bad_balloon_h}"
            )
        if not bom_has_material_col:
            issues.append("Assembly DRC (GB/T 10609.2): BOM missing required '材料' column header!")
        orphan_balloons = sorted(balloon_items - bom_items)
        uncalled_bom = sorted(bom_items - balloon_items)
        if orphan_balloons:
            issues.append(
                f"Assembly DRC (GB/T 4458.2): Orphan item balloons not in BOM: {orphan_balloons}"
            )
        if uncalled_bom:
            issues.append(
                f"Assembly DRC (GB/T 4458.2): BOM items missing balloons on drawing: {uncalled_bom}"
            )
        leader_crossings = 0
        for i in range(len(balloon_leaders)):
            for j in range(i + 1, len(balloon_leaders)):
                if _segs_strictly_cross(
                    balloon_leaders[i][0],
                    balloon_leaders[i][1],
                    balloon_leaders[j][0],
                    balloon_leaders[j][1],
                ):
                    leader_crossings += 1
                    issues.append(
                        f"Assembly DRC (GB/T 4458.2): Item balloon leaders cross! {balloon_leaders[i]} vs {balloon_leaders[j]}"
                    )
        assembly_drc = {
            "balloon_items": sorted(balloon_items),
            "bom_items": sorted(bom_items),
            "bom_has_material_col": bom_has_material_col,
            "leader_crossings": leader_crossings,
        }
    return assembly_drc


def _audit_entities(
    tables,
    ents,
    dxf_path,
    page,
    issues,
    caxa_compat,
    opaque_disks,
    *,
    profile: dp.DrawingProfile,
    dxf_blocks=None,
    norm_info: dict | None = None,
):
    (
        w_mm,
        h_mm,
        paper,
        pw,
        ph,
        margin_a,
        margin_c,
        is_a4,
        tb_x0,
        tb_y1,
        eff_mode,
        bom_top_y,
        pdf_text_items_audited,
        tech_exclude_boxes,
        pdf_occlusion_hits,
        pdf_mode,
        unclassified_strokes,
    ) = page
    # 2. Layers & strict 2:1 lineweights
    unmapped = Counter()
    nonprinting = set()
    layers = dp.parse_layer_table(tables)
    for obj in tables["LAYER"]:
        t = obj["tags"]
        nm = get_tag(t, 2, "")
        raw_lw = get_tag(t, 370, "-3")
        lw = _parse_int(raw_lw)
        if lw is None:
            issues.append(f"Malformed LAYER lineweight (group 370) on '{nm}': {raw_lw!r}")
            lw = -3
        lt = get_tag(t, 6, "")
        layers.setdefault(nm, {}).update(lw=lw, ltype=lt)

    layer_counts = Counter()
    layer0_kinds = Counter()
    explicit_lw_count = 0
    bad_lw_layers = set()
    styles_used = Counter()
    bad_text_styles = Counter()
    bad_heights = Counter()
    cn_under_min = []
    banned_hits = []
    hatches = 0
    dims = 0
    dim_meas_check = []
    hidden_count = 0
    center_count = 0
    datum_solids = []
    gdt_lines = []
    small_circles = []
    dim_arrows = []
    weld_hits = []
    frame_boxes = []
    center_segs = []
    gdt_boxes = []
    rough_boxes = []
    rough_lines = []
    callout_text_boxes = []
    all_arrows = []
    border_overflows = []

    # Pre-check GB_FS style handle & font (SHX gbenor+gbcbig vs TTF FangSong) + DIMSTYLE font parity
    gb_fs_is_shx = False
    gb_fs_handle = None
    f_primary = f_big = ""
    for obj in tables["STYLE"]:
        st_tags = obj["tags"]
        if get_tag(st_tags, 2, "") == "GB_FS":
            gb_fs_handle = str(get_tag(st_tags, 5, "") or "").upper()
            f_primary = str(get_tag(st_tags, 3, "") or "").lower()
            f_big = str(get_tag(st_tags, 4, "") or "").lower()
            if (
                f_primary.endswith(".shx")
                or _font_matches_shx(f_primary, "gbenor")
                or _font_matches_shx(f_big, "gbcbig")
            ):
                gb_fs_is_shx = True
            break

    dimstyle_txsty = {}
    for obj in tables.get("DIMSTYLE", []):
        dt = obj["tags"]
        dname = get_tag(dt, 2, "")
        tx_handle = str(get_tag(dt, 340, "") or "").upper()
        if dname:
            dimstyle_txsty[dname] = tx_handle
    dim_styles_used = set()

    # Assembly DRC & topology tracking
    balloon_items: set[int] = set()
    balloon_heights: list[float] = []
    balloon_leaders: list[tuple[tuple[float, float], tuple[float, float]]] = []
    bom_items: set[int] = set()
    bom_has_material_col = False
    tb_bom_invasions: list[tuple] = []
    clipped_ends = set()
    thick_lines: list[tuple[tuple[float, float], tuple[float, float]]] = []
    thick_poly_segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
    thick_open_poly_ends: list[tuple[tuple[float, float], int]] = []
    thin_break_segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
    thick_arcs: list[tuple[tuple[float, float], float, float, float]] = []
    thick_circles: list[tuple[tuple[float, float], float]] = []
    thick_bboxes: list[tuple[float, float, float, float]] = []
    metric_thread_callouts: list[tuple[str, tuple[float, float]]] = []
    dim_leader_segs: list[tuple[tuple[float, float], tuple[float, float]]] = []

    inner_x0, inner_y0, inner_x1, inner_y1 = (
        margin_a - 0.6,
        margin_c - 0.6,
        pw - margin_c + 0.6,
        ph - margin_c + 0.6,
    )
    corner_y_thresh = ph - margin_c - 18.0
    min_cn_h = 2.49 if is_a4 else 3.49

    for e in ents:
        k = e["kind"]
        t = e["tags"]
        if _is_hidden_or_paperspace(t):
            continue
        ly = get_tag(t, 8, "0")
        layer_counts[ly] += 1
        if ly == "0" and not profile.roles_of(ly) and not profile.is_exempt_layer(ly):
            layer0_kinds[k] += 1
        elw = get_tag(t, 370, None)
        if elw is not None:
            elw_int = _parse_int(elw)
            if elw_int is None:
                issues.append(f"Malformed entity lineweight (group 370) on {k}/{ly}: {elw!r}")
            elif elw_int not in (-1, -2):
                explicit_lw_count += 1
        lw = layers.get(ly, {}).get("lw", -3)
        if (
            profile.strict_2to1_lineweight
            and lw not in profile.allowed_lineweights
            and not profile.is_paper_edge_layer(ly)
            and not profile.is_exempt_layer(ly)
            and ly.casefold() != "defpoints"
        ):
            bad_lw_layers.add((ly, lw))

        # Pre-validate basic geometry coordinates to avoid crashes and silent NaN/degenerate leaks
        line_pts = None
        if k == "LINE":
            x1 = _parse_float(get_tag(t, 10, 0), 0.0)
            y1 = _parse_float(get_tag(t, 20, 0), 0.0)
            x2 = _parse_float(get_tag(t, 11, 0), 0.0)
            y2 = _parse_float(get_tag(t, 21, 0), 0.0)
            if None in (x1, y1, x2, y2):
                issues.append(f"Malformed/non-finite LINE coordinates on {ly}")
                continue
            line_pts = ((x1, y1), (x2, y2))

        poly_xs = poly_ys = None
        if k == "LWPOLYLINE":
            raw_xs = [v for c, v in t if c == 10]
            raw_ys = [v for c, v in t if c == 20]
            poly_xs = [_parse_float(v) for v in raw_xs]
            poly_ys = [_parse_float(v) for v in raw_ys]
            if len(poly_xs) != len(poly_ys) or any(v is None for v in poly_xs + poly_ys):
                issues.append(f"Malformed/non-finite LWPOLYLINE coordinates on {ly}")
                continue
            for c, v in t:
                if c == 42:
                    bf = _parse_float(v)
                    if bf is None or abs(bf) > 1e-9:
                        issues.append(
                            f"Unsupported nonzero/malformed LWPOLYLINE bulge (group 42) on {ly}: convert arc segments to ARC/LINE!"
                        )
                        break

        circ_vals = None
        if k == "CIRCLE":
            cx = _parse_float(get_tag(t, 10, 0), 0.0)
            cy = _parse_float(get_tag(t, 20, 0), 0.0)
            cr = _parse_float(get_tag(t, 40, 0), 0.0)
            if None in (cx, cy, cr) or cr <= 0.0:
                issues.append(
                    f"Invalid/non-positive CIRCLE geometry on {ly} (r={get_tag(t, 40)!r})"
                )
                continue
            circ_vals = (cx, cy, cr)

        arc_vals = None
        if k == "ARC":
            cx = _parse_float(get_tag(t, 10, 0), 0.0)
            cy = _parse_float(get_tag(t, 20, 0), 0.0)
            cr = _parse_float(get_tag(t, 40, 0), 0.0)
            a0d = _parse_float(get_tag(t, 50, 0), 0.0)
            a1d = _parse_float(get_tag(t, 51, 0), 0.0)
            if None in (cx, cy, cr, a0d, a1d) or cr <= 0.0:
                issues.append(f"Invalid/non-positive ARC geometry on {ly}")
                continue
            arc_vals = (cx, cy, cr, a0d, a1d)

        solid_pts = None
        if k == "SOLID":
            p1x, p1y = _parse_float(get_tag(t, 10, 0), 0.0), _parse_float(get_tag(t, 20, 0), 0.0)
            p2x, p2y = _parse_float(get_tag(t, 11, 0), 0.0), _parse_float(get_tag(t, 21, 0), 0.0)
            p3x, p3y = _parse_float(get_tag(t, 12, 0), 0.0), _parse_float(get_tag(t, 22, 0), 0.0)
            if None in (p1x, p1y, p2x, p2y, p3x, p3y):
                issues.append(f"Malformed/non-finite SOLID vertices on {ly}")
                continue
            solid_pts = ((p1x, p1y), (p2x, p2y), (p3x, p3y))

        txt_vals = None
        if k in ("MTEXT", "TEXT"):
            th = _parse_float(get_tag(t, 40, "0"))
            if th is None:
                issues.append(
                    f"Malformed/non-finite {k} text height (group 40) on {ly}: {get_tag(t, 40)!r}"
                )
                continue
            tx = _parse_float(get_tag(t, 10, "0"), 0.0)
            ty = _parse_float(get_tag(t, 20, "0"), 0.0)
            if None in (tx, ty):
                issues.append(f"Malformed/non-finite {k} coordinates on {ly}")
                continue
            txt_vals = (tx, ty, th)

        exempt = (profile.is_exempt_layer(ly) or ly.casefold() == "defpoints") and ly not in profile.mixed_layers
        if k not in {"POINT", "SEQEND", "VIEWPORT", "ATTDEF"}:
            if not layers.get(ly, {}).get("printable", True):
                if profile.entity_has_role(e, "contour", layer_table=layers):
                    nonprinting.add(ly)
            elif not exempt and not profile.entity_roles(e, layer_table=layers) and not profile.is_paper_edge_layer(ly):
                unmapped[ly] += 1
        is_contour = profile.entity_has_role(e, "contour", layer_table=layers)
        is_thin = profile.entity_has_role(e, "thin", layer_table=layers)
        is_hidden = profile.entity_has_role(e, "hidden", layer_table=layers)
        is_center = profile.entity_has_role(e, "center", layer_table=layers)
        is_dim = profile.entity_has_role(e, "dimension", layer_table=layers)
        is_gdt = profile.entity_has_role(e, "gdt_datum", layer_table=layers)
        is_rough = profile.entity_has_role(e, "roughness", layer_table=layers)
        is_text = profile.entity_has_role(e, "text_notes", layer_table=layers)
        is_frame_thick = profile.entity_has_role(e, "frame_thick", layer_table=layers)
        is_balloon = profile.entity_has_role(e, "balloon", layer_table=layers)

        if is_hidden:
            hidden_count += 1
        if is_center:
            center_count += 1
            if line_pts is not None:
                center_segs.append(line_pts)

        # Inner frame overflow check (exclude frame/titleblock/paper-edge/exempt layers and exact paper trim rect)
        is_paper_rect = (
            profile.paper_edge_exempt
            and poly_xs is not None
            and len(poly_xs) >= 4
            and abs(min(poly_xs)) <= 0.6
            and abs(min(poly_ys)) <= 0.6
            and abs(max(poly_xs) - pw) <= 0.6
            and abs(max(poly_ys) - ph) <= 0.6
        )
        if not profile.is_frame_entity(e, layer_table=layers) and not exempt and not is_paper_rect:
            if line_pts is not None:
                for px, py in line_pts:
                    if not (inner_x0 <= px <= inner_x1 and inner_y0 <= py <= inner_y1):
                        border_overflows.append((k, ly, round(px, 1), round(py, 1)))
                        break
            elif poly_xs is not None:
                for px, py in zip(poly_xs, poly_ys):
                    if not (inner_x0 <= px <= inner_x1 and inner_y0 <= py <= inner_y1):
                        border_overflows.append((k, ly, round(px, 1), round(py, 1)))
                        break
            elif circ_vals is not None:
                cx, cy, r = circ_vals
                if not (
                    inner_x0 <= cx - r
                    and cx + r <= inner_x1
                    and inner_y0 <= cy - r
                    and cy + r <= inner_y1
                ):
                    border_overflows.append((k, ly, round(cx, 1), round(cy, 1)))
            elif txt_vals is not None:
                px, py, _ = txt_vals
                if not (inner_x0 <= px <= inner_x1 and inner_y0 <= py <= inner_y1):
                    border_overflows.append((k, ly, round(px, 1), round(py, 1)))

        # Title-Block & BOM invasion check (views/dims/GD&T/roughness/balloons must NEVER enter Title Block or BOM!)
        if is_contour or is_dim or is_gdt or is_rough or is_balloon:
            inv_pts = []
            if k == "DIMENSION":
                for cx_k, cy_k in ((10, 20), (11, 21)):
                    dx_p = _parse_float(get_tag(t, cx_k, 0), 0.0)
                    dy_p = _parse_float(get_tag(t, cy_k, 0), 0.0)
                    if dx_p is not None and dy_p is not None:
                        inv_pts.append((dx_p, dy_p))
            elif line_pts is not None:
                inv_pts.extend(line_pts)
            elif poly_xs is not None:
                inv_pts.extend(zip(poly_xs, poly_ys))
            elif circ_vals is not None:
                cx, cy, r = circ_vals
                inv_pts.extend([(cx - r, cy), (cx + r, cy), (cx, cy - r), (cx, cy + r)])
            elif arc_vals is not None:
                cx, cy, r, a0d, a1d = arc_vals
                a0, a1 = math.radians(a0d), math.radians(a1d)
                inv_pts.extend(
                    [
                        (cx + r * math.cos(a0), cy + r * math.sin(a0)),
                        (cx + r * math.cos(a1), cy + r * math.sin(a1)),
                    ]
                )
            elif txt_vals is not None:
                inv_pts.append((txt_vals[0], txt_vals[1]))
            for px, py in inv_pts:
                if px > tb_x0 + 1.0 and py < bom_top_y - 1.0:
                    tb_bom_invasions.append((k, ly, round(px, 1), round(py, 1)))
                    break

        if k == "HATCH":
            hatches += 1
        if k == "DIMENSION":
            dims += 1
            d_sty = get_tag(t, 3, "")
            if d_sty:
                dim_styles_used.add(d_sty)
            # Group 42 is optional. Never invent zero when the cache is absent or non-finite.
            cached = get_tag(t, 42)
            meas = _parse_float(cached) if cached is not None else None
            if cached is not None and (meas is None or meas < 0.0):
                issues.append(
                    f"Dimension {get_tag(t, 5)} has invalid cached measurement (group 42={cached!r})"
                )
                meas = None
            derived = None
            kind_raw = _parse_int(get_tag(t, 70, "0"), 0)
            kind = (kind_raw & 15) if kind_raw is not None else -1
            if kind in (0, 1, 3, 4):
                source = e.get("measurement_tags", t)
                style = next((row["tags"] for row in tables["DIMSTYLE"]
                              if get_tag(row["tags"], 2) == d_sty), [])
                derived = endpoint_measurement(source, kind, style)
                if derived is None:
                    issues.append(f"DIMENSION_GEOMETRY_UNVERIFIED: {get_tag(t, 5)}")
                elif meas is None:
                    meas = derived
            if meas is None or not math.isfinite(meas):
                issues.append(f"Dimension {get_tag(t, 5)} has no cached or recoverable measurement")
                meas = None
            else:
                meas = round(meas, 6)
            if kind == 3:
                for part in (dxf_blocks or {}).get(get_tag(t, 2), []):
                    if part["kind"] in ("TEXT", "MTEXT"):
                        label = diameter_text(get_tag(part["tags"], 1, ""))
                        if re.search(r"(?:%%c|[∅Ø⌀])\s*(?:%%c|[∅Ø⌀])", label):
                            issues.append(f"DUPLICATE_DIAMETER_SYMBOL: {get_tag(t, 5)}")
            ovr = get_tag(t, 1, "")
            if "\u2212" in ovr:
                issues.append(
                    f"Unicode minus U+2212 found in DIMENSION override '{ovr}' (use ASCII '-' for FangSong!)"
                )
            if "Ø" in ovr:
                issues.append(f"Non-GB Latin 'Ø' found in DIMENSION override '{ovr}' (use '%%c'!)")
            for pat in BANNED_PATTERNS:
                if re.search(pat, ovr):
                    banned_hits.append((pat, ovr[:40]))
            dim_meas_check.append(
                {
                    "kind": kind,
                    "meas": meas,
                    "ovr": ovr,
                    "group42": cached is not None,
                    "linear_from_endpoints": round(derived, 6) if derived is not None else None,
                }
            )
            problem = override_problem(dim_meas_check[-1])
            if problem:
                issues.append(f"{problem}: dimension {get_tag(t, 5)}")

        if txt_vals is not None:
            tx, ty, raw_h = txt_vals
            st = get_tag(t, 7, "")
            styles_used[st] += 1
            if profile.allowed_text_styles is not None and st not in profile.allowed_text_styles:
                bad_text_styles[st] += 1
            h = round(raw_h, 2)
            if h not in GB_HEIGHTS:
                bad_heights[h] += 1
            raw = "".join(v for c, v in t if c in (3, 1))
            raw = re.sub(r"\\U\+([0-9A-Fa-f]{4})", lambda m: chr(int(m[1], 16)), raw)
            if "Ø" in raw:
                issues.append(
                    f"Non-GB Latin 'Ø' found in text '{raw[:40]}' (use %%c with gbenor.shx or {{\\fgdt;n}}!)"
                )
            if "φ" in raw or "Φ" in raw:
                issues.append(
                    f"Greek 'φ'/'Φ' found in MTEXT '{raw[:40]}' (use %%c with gbenor.shx or {{\\fgdt;n}}!)"
                )
            if profile.strict_gb_style and (not gb_fs_is_shx) and ("%%c" in raw or "%%C" in raw):
                issues.append(
                    f"TTF MTEXT uses '%%c' in '{raw[:40]}' (FangSong renders %%c as Greek φ; switch to gbt_shx or {{\\fgdt;n}}!)"
                )
            clean = re.sub(r"\\P", "\n", raw)
            clean = re.sub(r"\\[A-Za-z][^;]*;", "", clean).replace("{", "").replace("}", "").strip()
            if any("\u4e00" <= ch <= "\u9fff" for ch in clean) and h < min_cn_h:
                cn_under_min.append((h, clean[:30]))
            for pat in BANNED_PATTERNS:
                if re.search(pat, clean):
                    banned_hits.append((pat, clean[:40]))
            if eff_mode == "part":
                for wpat in WELD_PATTERNS:
                    if re.search(wpat, clean):
                        weld_hits.append((wpat, clean[:40]))

            rot = _parse_float(get_tag(t, 50, "0"), 0.0) or 0.0
            dx_dir = _parse_float(get_tag(t, 11, "1"), 1.0)
            dy_dir = _parse_float(get_tag(t, 21, "0"), 0.0)
            if dx_dir is None or dy_dir is None:
                dx_dir, dy_dir = 1.0, 0.0
            is_vert_txt = (abs(rot) > 0.2) or (abs(dy_dir) > abs(dx_dir))

            if is_balloon and clean.isdigit() and not clean.isdecimal():
                issues.append(f"Ambiguous balloon number: {clean[:30]}")
            if is_balloon and clean.isdecimal():
                balloon_items.add(int(clean))
                balloon_heights.append(h)

            if (
                eff_mode == "assembly"
                and is_text
                and tb_x0 <= tx <= pw - margin_c
                and tb_y1 <= ty <= bom_top_y + 1.0
            ):
                if clean == "材料":
                    bom_has_material_col = True
                elif tx <= tb_x0 + 12.0 and clean.isdecimal():
                    bom_items.add(int(clean))

            if is_rough and clean.startswith("Ra") and ty < corner_y_thresh:
                tw = max(7.0, len(clean) * h * 0.55)
                if not is_vert_txt:
                    rough_boxes.append(
                        (tx - tw / 2.0, ty - h * 0.45, tx + tw / 2.0, ty + h * 0.45, clean)
                    )
                else:
                    rough_boxes.append(
                        (tx - h * 0.45, ty - tw / 2.0, tx + h * 0.45, ty + tw / 2.0, clean)
                    )
            elif (
                is_text
                and ("%%c" in raw or "{\\fgdt;n}" in raw or re.search(r"\bM\d+", clean))
                and ty > tb_y1 + 8.0
                and tx < pw - margin_c - 10.0
            ):
                vis = clean.replace("%%c", "O")
                tw = max(8.0, len(vis) * h * 0.48)
                callout_text_boxes.append(
                    (tx - tw / 2.0, ty - h * 0.55, tx + tw / 2.0, ty + h * 0.55, clean[:24])
                )
                if re.match(r"^(?:\d+[×x])?M\d+", clean):
                    metric_thread_callouts.append((clean[:24], (tx, ty)))

        if is_thin and poly_xs is not None:
            pts_p = list(zip(poly_xs, poly_ys))
            for ii in range(len(pts_p) - 1):
                thin_break_segs.append((pts_p[ii], pts_p[ii + 1]))

        if is_contour:
            if line_pts is not None:
                pa, pb = line_pts
                clipped_ends.update((len(thick_lines), i) for i, clipped in
                                    enumerate(e.get("clipped_ends", ())) if clipped)
                thick_lines.append((pa, pb))
            elif poly_xs is not None:
                flg = _parse_int(get_tag(t, 70, "0"), 0) or 0
                pts_p = list(zip(poly_xs, poly_ys))
                base_idx = len(thick_poly_segs)
                for ii in range(len(pts_p) - 1):
                    thick_poly_segs.append((pts_p[ii], pts_p[ii + 1]))
                if (flg & 1) and len(pts_p) >= 2:
                    thick_poly_segs.append((pts_p[-1], pts_p[0]))
                elif len(pts_p) >= 2:
                    thick_open_poly_ends.append((pts_p[0], base_idx))
                    thick_open_poly_ends.append((pts_p[-1], len(thick_poly_segs) - 1))
                if poly_xs and poly_ys:
                    thick_bboxes.append((min(poly_xs), min(poly_ys), max(poly_xs), max(poly_ys)))
            elif arc_vals is not None:
                cx, cy, ar, a0d, a1d = arc_vals
                ac = (cx, cy)
                thick_arcs.append((ac, ar, a0d, a1d))
                # Approximate arc bbox conservatively using endpoints + cardinal points inside sweep
                a0, a1 = a0d % 360.0, a1d % 360.0
                span = (a1 - a0) % 360.0
                apts = [
                    (
                        ac[0] + ar * math.cos(math.radians(a0)),
                        ac[1] + ar * math.sin(math.radians(a0)),
                    ),
                    (
                        ac[0] + ar * math.cos(math.radians(a1)),
                        ac[1] + ar * math.sin(math.radians(a1)),
                    ),
                ]
                for card in (0.0, 90.0, 180.0, 270.0):
                    if ((card - a0) % 360.0) <= span:
                        apts.append(
                            (
                                ac[0] + ar * math.cos(math.radians(card)),
                                ac[1] + ar * math.sin(math.radians(card)),
                            )
                        )
                thick_bboxes.append(
                    (
                        min(p[0] for p in apts),
                        min(p[1] for p in apts),
                        max(p[0] for p in apts),
                        max(p[1] for p in apts),
                    )
                )
            elif circ_vals is not None:
                cx, cy, cr = circ_vals
                cc = (cx, cy)
                thick_circles.append((cc, cr))
                thick_bboxes.append((cc[0] - cr, cc[1] - cr, cc[0] + cr, cc[1] + cr))
        if is_dim and line_pts is not None:
            dim_leader_segs.append(line_pts)

        if is_balloon and line_pts is not None:
            p1, p2 = line_pts
            if math.hypot(p2[0] - p1[0], p2[1] - p1[1]) > 1.0:
                balloon_leaders.append((p1, p2))

        if is_contour and circ_vals is not None:
            cx, cy, rc = circ_vals
            if 0.2 <= rc <= 3.0:
                small_circles.append((cx, cy, rc))
        if is_dim and solid_pts is not None:
            p1, p2, p3 = solid_pts
            d12 = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
            d23 = math.hypot(p3[0] - p2[0], p3[1] - p2[1])
            d31 = math.hypot(p1[0] - p3[0], p1[1] - p3[1])
            _, apex = min([(d12, p3), (d23, p1), (d31, p2)], key=lambda x: x[0])
            dim_arrows.append(apex)
        if is_rough and line_pts is not None:
            rough_lines.append(line_pts)
        if is_rough and poly_xs is not None:
            xs, ys = poly_xs, poly_ys
            if len(xs) == 3 and len(ys) == 3:
                is_canonical_0 = (xs[0] < xs[1] < xs[2]) and (ys[0] > ys[1]) and (ys[2] > ys[1])
                is_canonical_90 = (xs[0] < xs[1]) and (xs[2] < xs[1]) and (ys[0] < ys[1] < ys[2])
                if not (is_canonical_0 or is_canonical_90):
                    issues.append(
                        f"GB/T 131-2006 non-canonical (mirrored/inverted/left-pointing) roughness symbol at tip ({xs[1]:.1f}, {ys[1]:.1f})!"
                    )
                if ys[1] < corner_y_thresh:
                    rough_boxes.append((min(xs), min(ys) + 0.35, max(xs), max(ys), "V-hook"))
        if is_gdt and poly_xs is not None:
            xs, ys = poly_xs, poly_ys
            if len(xs) in (4, 5) and len(ys) in (4, 5):
                bw, bh = max(xs) - min(xs), max(ys) - min(ys)
                if 3.5 <= bh <= 9.0 and bw >= 3.5:
                    gdt_boxes.append((min(xs), min(ys), max(xs), max(ys)))
        if (is_thin or is_dim or is_gdt or is_rough) and solid_pts is not None:
            p1, p2, p3 = solid_pts
            d12 = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
            d23 = math.hypot(p3[0] - p2[0], p3[1] - p2[1])
            d31 = math.hypot(p1[0] - p3[0], p1[1] - p3[1])
            s_arr = sorted([d12, d23, d31])
            if s_arr[0] <= 1.5 and 1.8 <= s_arr[2] <= 4.0:
                _, apex = min([(d12, p3), (d23, p1), (d31, p2)], key=lambda x: x[0])
                arr_role = "gdt_datum" if is_gdt else ("dimension" if is_dim else ("roughness" if is_rough else "thin"))
                all_arrows.append((arr_role, apex))
        if is_frame_thick and poly_xs is not None:
            if poly_xs and poly_ys:
                frame_boxes.append(
                    (
                        round(min(poly_xs), 1),
                        round(min(poly_ys), 1),
                        round(max(poly_xs) - min(poly_xs), 1),
                        round(max(poly_ys) - min(poly_ys), 1),
                    )
                )
        if is_gdt:
            if solid_pts is not None:
                p1, p2, p3 = solid_pts
                d12 = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
                d23 = math.hypot(p3[0] - p2[0], p3[1] - p2[1])
                d31 = math.hypot(p1[0] - p3[0], p1[1] - p3[1])
                sides = sorted([round(d12, 2), round(d23, 2), round(d31, 2)])
                if sides[0] > 2.6:
                    datum_solids.append({"pts": [p1, p2, p3], "sides": sides})
                else:
                    if sides[2] > 2.0:
                        pairs_d = [(d12, p3, p1, p2), (d23, p1, p2, p3), (d31, p2, p3, p1)]
                        _, apex, b1, b2 = min(pairs_d, key=lambda x: x[0])
                        bmid = ((b1[0] + b2[0]) / 2, (b1[1] + b2[1]) / 2)
                        ang = round(
                            math.degrees(math.atan2(apex[1] - bmid[1], apex[0] - bmid[0])), 1
                        )
                        mod90 = min(abs(ang % 90), 90 - abs(ang % 90))
                        gdt_lines.append(
                            {
                                "apex": (round(apex[0], 1), round(apex[1], 1)),
                                "ang": ang,
                                "ortho": mod90 < 2.0,
                            }
                        )
            elif line_pts is not None:
                gdt_lines.append({"line": line_pts})

    # Include all non-isolated thick lines in thick_bboxes (fixes short part wall edges <= 6.5 mm
    # while still excluding standalone section-cut mark strokes floating outside contours!)
    def _line_connects_contour(idx: int, pa, pb) -> bool:
        for ep in (pa, pb):
            for jdx, (qa, qb) in enumerate(thick_lines):
                if jdx != idx and _pt_seg_dist(ep, qa, qb) <= 0.25:
                    return True
            for qa, qb in thick_poly_segs:
                if _pt_seg_dist(ep, qa, qb) <= 0.25:
                    return True
            for ac, ar, aa0, aa1 in thick_arcs:
                if _pt_arc_dist(ep, ac, ar, aa0, aa1) <= 0.25:
                    return True
            for cc, cr in thick_circles:
                if abs(math.hypot(ep[0] - cc[0], ep[1] - cc[1]) - cr) <= 0.25:
                    return True
        return False

    for idx, (pa, pb) in enumerate(thick_lines):
        if math.hypot(pb[0] - pa[0], pb[1] - pa[1]) > 6.5 or _line_connects_contour(idx, pa, pb):
            thick_bboxes.append(
                (min(pa[0], pb[0]), min(pa[1], pb[1]), max(pa[0], pb[0]), max(pa[1], pb[1]))
            )

    _check_line_roughness_hooks(rough_lines, issues)

    if layer0_kinds:
        total_l0 = sum(layer0_kinds.values())
        if total_l0 <= 3:
            for lk, cnt in sorted(layer0_kinds.items()):
                for _ in range(cnt):
                    issues.append(f"Entity {lk} placed on layer 0!")
        else:
            detail = ", ".join(f"{lk}×{cnt}" for lk, cnt in sorted(layer0_kinds.items()))
            issues.append(f"Layer 0 used by {total_l0} entities ({detail})!")

    datum_check, arrows_only, gb_fs_info = _check_datum_and_style(
        bad_heights,
        bad_lw_layers,
        bad_text_styles,
        banned_hits,
        border_overflows,
        cn_under_min,
        datum_solids,
        explicit_lw_count,
        gdt_lines,
        is_a4,
        issues,
        profile,
        tables,
        tb_bom_invasions,
        weld_hits,
    )
    contour_label = (
        "01_粗实线_轮廓"
        if profile.is_default_gb_skill
        else f"contour({profile.name})"
    )
    _check_contour_ends(
        center_segs,
        dims,
        issues,
        pdf_text_items_audited,
        thick_arcs,
        thick_circles,
        thick_lines,
        thick_open_poly_ends,
        thick_poly_segs,
        thin_break_segs,
        contour_label=contour_label, clipped_ends=clipped_ends,
    )
    views, proj_checks = _check_view_alignment(issues, thick_bboxes)
    masks = _check_thread_and_masks(
        caxa_compat,
        dim_arrows,
        dim_leader_segs,
        dim_styles_used,
        dimstyle_txsty,
        f_big,
        f_primary,
        gb_fs_handle,
        gb_fs_is_shx,
        issues,
        metric_thread_callouts,
        opaque_disks,
        profile,
        small_circles,
        thick_circles,
        thick_lines,
        thick_poly_segs,
    )
    _check_annotation_spacing(
        all_arrows, callout_text_boxes, center_segs, dim_leader_segs, gdt_boxes, issues, rough_boxes
    )
    assembly_drc = _check_title_and_bom(
        balloon_heights,
        balloon_items,
        balloon_leaders,
        bom_has_material_col,
        bom_items,
        eff_mode,
        frame_boxes,
        is_a4,
        issues,
        profile,
    )

    # Unified DXF text-vs-contour/hidden geometric collision check (catches rotated SHX
    # DIMENSION text crossing arcs/circles/hidden walls that PDF text export omits!)
    excl_zones = [
        (tb_x0 - 2.0, margin_c - 2.0, pw - margin_c + 2.0, bom_top_y + 2.0),
        *tech_exclude_boxes,
    ]
    dxf_text_collisions = dp.extract_text_geometry_collisions(
        ents,
        dxf_blocks,
        profile,
        obstacle_roles=("contour", "hidden"),
        exclude_zones=excl_zones,
        inset=0.15,
        layer_table=layers,
    )
    grouped_hits: dict[tuple[str, str], list[dict]] = {}
    for hit in dxf_text_collisions:
        grouped_hits.setdefault((hit["text_handle"], hit["obstacle_role"]), []).append(hit)
    for (_, obs_role), group in sorted(grouped_hits.items()):
        first = group[0]
        hx, hy = first["xy_mm"]
        # Skip duplicate report if PDF layer already flagged this exact text at this spot
        if any(
            abs(hx - px) < 3.0 and abs(hy - py) < 3.0 and (ptxt in first["text"] or first["text"] in ptxt)
            for ptxt, px, py in pdf_occlusion_hits
        ):
            continue
        kinds = sorted({g["obstacle_kind"] for g in group})
        issues.append(
            f"Text-geometry occlusion (GB/T 4458.4 4.4.4, DXF {first['text_source']}): "
            f"'{first['text']}' crosses {obs_role} {'/'.join(kinds)} ({len(group)} hit(s)) at ({hx:.1f},{hy:.1f})!"
        )

    if unmapped:
        issues.append(f"UNMAPPED_ACTIVE_LAYERS: {dict(unmapped)}")
    if nonprinting:
        issues.append(f"NONPRINTING_GEOMETRY: {sorted(nonprinting)}")
    norm_sheet = dp.normalize_sheet(ents, profile, mode=eff_mode, layer_table=layers)
    if "contour" in norm_sheet.unaudited_roles and norm_sheet.visible_count > 0:
        issues.append(
            f"Profile '{profile.name}' matched 0 visible contour entities (unaudited_roles={norm_sheet.unaudited_roles})!"
        )
    if profile.is_partial:
        issues.append(
            f"PARTIAL_AUTO_PROFILE: low-confidence auto profile inference (confidence={profile.confidence:.2f}, "
            f"notes={list(profile.inferred_notes)}); supply --map <profile.json> for full audit!"
        )

    out_res = {
        "drawing": dxf_path.stem,
        "paper": paper,
        "mode": eff_mode,
        "profile": profile.summary(),
        "profile_status": profile.profile_status,
        "pdf_mode": pdf_mode,
        "unclassified_strokes": unclassified_strokes,
        "unmapped_active_layers": dict(unmapped),
        "unaudited_roles": norm_sheet.unaudited_roles,
        "pdf_mm": [w_mm, h_mm],
        "gb_fs_style": gb_fs_info,
        "styles_used": dict(styles_used),
        "frame_and_tb_boxes": frame_boxes,
        "explicit_lw_overrides": explicit_lw_count,
        "hatches": hatches,
        "native_dims": dims,
        "hidden_lines": hidden_count,
        "center_lines": center_count,
        "datum_triangles": datum_check,
        "gdt_arrows": arrows_only,
        "datum_and_gdt_cells": len(gdt_boxes),
        "pdf_text_items_audited": pdf_text_items_audited,
        "dxf_text_collisions": dxf_text_collisions,
        "view_clusters": views,
        "projection_checks": proj_checks,
        "opaque_disks_mm": masks,
        "dimension_styles": {nm: dimstyle_txsty.get(nm) for nm in sorted(dim_styles_used)},
        "assembly_drc": assembly_drc,
        "dim_measurements": dim_meas_check,
        "issues_count": len(issues),
        "issues": issues,
    }
    if norm_info is not None:
        out_res["normalization"] = norm_info
    return out_res


def audit_pair(
    dxf_path: Path | str,
    pdf_path: Path | str,
    expected_paper: str = "auto",
    mode: str = "auto",
    caxa_compat: bool = False,
    *,
    opaque_disks=(),
    parsed_dxf=None,
    pdf_document=None,
    profile=None,
    dxf_blocks=None,
    layout_name=None,
    normalized=None,
):
    dxf_path = Path(dxf_path)
    pdf_path = Path(pdf_path)
    if normalized is not None:
        norm_dxf = normalized.checked()
    else:
        if parsed_dxf is None and dxf_blocks is None:
            (tables, ents), dxf_blocks, bbases = read_sheet(dxf_path)
        else:
            tables, ents = parse_dxf(dxf_path) if parsed_dxf is None else parsed_dxf
            if dxf_blocks is None and dxf_path.is_file():
                dxf_blocks = parse_blocks(dxf_path)
            bbases = sn.read_block_bases(dxf_path) if (dxf_path.is_file() and dxf_blocks) else {}
        paper_hint = None if expected_paper == "auto" else expected_paper
        expand_all = profile not in (None, "gb_skill") and not (
            isinstance(profile, dp.DrawingProfile) and profile.is_default_gb_skill
        )
        norm_dxf = sn.normalize_parsed(
            tables,
            ents,
            dxf_blocks,
            block_bases=bbases,
            expand_all_inserts=expand_all,
            expected_paper=paper_hint, layout_name=layout_name,
        ).checked()
    tables, ents, dxf_blocks = norm_dxf.tables, norm_dxf.entities, norm_dxf.blocks
    prof = dp.bind_profile(profile, tables, ents)
    issues: list[str] = []

    with open_pdf(pdf_path, pdf_document) as pdf_doc:
        if pdf_document is None:
            pdf_doc._drawing_paths = {}
        page = _audit_print(ents, expected_paper, issues, mode, pdf_doc, prof)

        if prof.is_default_gb_skill and len(pdf_doc) == 1:
            from release_gate import title_candidates, verified_title
            dx, printed = title_candidates(dxf_path, pdf_path, page.paper, parsed_dxf=(tables, ents),
                                           pdf_document=pdf_doc, profile=prof)
            try:
                verified_title(dx, printed, prof)
            except ValueError as exc:
                issues.append(f"TITLE_ID: {exc}")

        # Preserve raw INSERTs for the manifest and BOM checks. Expand only
        # the already-normalized, simple zero-base blocks for registration.
        plot_entities = ents
        if any(e["kind"] == "INSERT" for e in ents):
            plot_entities = sn.normalize_parsed(
                tables, ents, dxf_blocks, expand_all_inserts=True,
                normalize_scaled_frame=False, normalize_paperspace=False,
            ).checked().entities
        evidence = (registration(pdf_doc[0], plot_entities, prof, dp.parse_layer_table(tables))
                    if len(pdf_doc) == 1 else None)
        if evidence and evidence["rule"]:
            issues.append(f"{evidence['rule']}: {evidence['ink_hits']}/{evidence['samples']} outline samples")

    result = _audit_entities(
        tables,
        ents,
        dxf_path,
        page,
        issues,
        caxa_compat,
        opaque_disks,
        profile=prof,
        dxf_blocks=dxf_blocks,
        norm_info=norm_dxf.summary() if norm_dxf.normalized else None,
    )
    result["registration"] = evidence
    return result


def main():
    ap = argparse.ArgumentParser(
        description="Dual-layer GB/T mechanical drawing auditor (DXF + PDF)."
    )
    ap.add_argument(
        "target",
        type=Path,
        nargs="?",
        default=Path(__file__).resolve().parent / "试点样图",
        help="Single .dxf file or directory containing .dxf/.pdf pairs",
    )
    ap.add_argument(
        "--paper", default="auto", choices=["auto", "A4", "A4V", "A3", "A2", "A1", "A0"]
    )
    ap.add_argument("--mode", default="auto", choices=["auto", "part", "assembly"])
    ap.add_argument(
        "--caxa-compat",
        action="store_true",
        help="Require GB_FS dual SHX (static only, not TTF or a CAXA reopen)",
    )
    report = ap.add_mutually_exclusive_group()
    report.add_argument("--json-out", type=Path, default=None)
    report.add_argument(
        "--no-write", action="store_true", help="console only, do not write audit_result.json"
    )
    ap.add_argument(
        "--opaque-disks",
        type=Path,
        help="JSON {DXF stem: [[cx,cy,r], ...]} in paper mm for opaque shaft ends; straight contours only",
    )
    ap.add_argument(
        "--strict",
        action="store_true",
        help="Exit nonzero on findings, empty input, or unmatched masks",
    )
    dp.add_profile_args(ap)
    args = ap.parse_args()

    try:
        prof = dp.profile_from_args(args)
    except (OSError, ValueError) as exc:
        ap.error(str(exc))

    dxfs = [args.target] if args.target.is_file() else sorted(args.target.glob("*.dxf"))
    masks = _read_json(args.opaque_disks) if args.opaque_disks else {}
    if not dxfs or (args.strict and set(masks) - {x.stem for x in dxfs}):
        ap.error("Empty DXF set or unmatched opaque disk drawing name")
    results = []
    for dxf in dxfs:
        pdf = dxf.with_suffix(".pdf")
        res = audit_pair(
            dxf,
            pdf,
            expected_paper=args.paper,
            mode=args.mode,
            caxa_compat=args.caxa_compat,
            opaque_disks=masks.get(dxf.stem, []),
            profile=prof, layout_name=args.layout_name,
        )
        results.append(res)
        asm_tag = ""
        if res["assembly_drc"]:
            ad = res["assembly_drc"]
            asm_tag = f" | BOM={len(ad['bom_items'])} BALLOONS={len(ad['balloon_items'])} CROSS={ad['leader_crossings']}"
        un_tag = f" | UNAUDITED={','.join(res['unaudited_roles'])}" if res["unaudited_roles"] else ""
        pname = res["profile"]["profile_name"]
        pstat = f":{res['profile_status']}" if res.get("profile_status") != "EXPLICIT" else ""
        print(
            f"=== {res['drawing']} [{res['paper']}/{res['mode']}/{pname}{pstat}] === issues={res['issues_count']} | "
            f"PDF={res['pdf_mm']} ({res['pdf_mode']}) | PDF_TXT={res['pdf_text_items_audited']} | HATCH={res['hatches']} | DIMS={res['native_dims']} | "
            f"HIDDEN={res['hidden_lines']} | CENTER={res['center_lines']} | DATUMS={len(res['datum_triangles'])}{asm_tag}{un_tag}"
        )
        for it in res["issues"]:
            print("  [ISSUE]", it)

    out_json = args.json_out or (
        (args.target.parent if args.target.is_file() else args.target) / "audit_result.json"
    )
    if not args.no_write:
        if out_json.resolve() in {
            p.resolve()
            for dxf in dxfs
            for p in (dxf, dxf.with_suffix(".pdf"), dxf.with_suffix(".dwg"))
        }:
            ap.error("report path must not overwrite a drawing")
        out_json.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.strict and any(res["issues"] for res in results):
        raise SystemExit(1)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError) as exc:
        print(json.dumps({"status": "UNVERIFIED", "reason": str(exc)}, ensure_ascii=False))
        raise SystemExit(2)
