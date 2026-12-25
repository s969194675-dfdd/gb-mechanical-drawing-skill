"""Synthetic GB/T-compliant DXF/PDF/DWG fixture builders for offline regression tests.

Generates self-contained temporary drawing packages (zero external workspace files,
zero personal/project data) with strict GB/T layers, GB_FS SHX style, GB_DIM dimstyle,
first-angle frames, title blocks, BOMs, anonymous dimension blocks, and layered PDFs.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import fitz

from _common import drawing_no, sha
from drawing_io import open_pdf

MM = 72.0 / 25.4
OUTLINE = "01_粗实线_轮廓"
THIN = "02_细实线_一般"
HIDDEN = "03_细虚线_不可见"
CENTER = "04_细点画线_中心"
PHANTOM = "05_细双点画线_假想"
HATCH = "06_剖面线"
DIM = "07_尺寸标注"
GDT = "08_几何公差与基准"
SURF = "09_表面结构"
TEXT = "10_文字与技术要求"
FRAME_THICK = "11_图框与标题栏_粗"
FRAME_THIN = "12_图框与标题栏_细"
BALLOON = "13_装配序号"

PAPER_SPECS = {
    "A4": (297.0, 210.0, 25.0, 5.0, 32.0),
    "A3": (420.0, 297.0, 25.0, 5.0, 56.0),
    "A2": (594.0, 420.0, 25.0, 10.0, 56.0),
    "A1": (841.0, 594.0, 25.0, 10.0, 56.0),
    "A0": (1189.0, 841.0, 25.0, 10.0, 56.0),
}

LAYERS = [
    (OUTLINE, "Continuous", 50, 7),
    (THIN, "Continuous", 25, 7),
    (HIDDEN, "HIDDEN2", 25, 7),
    (CENTER, "CENTER2", 25, 1),
    (PHANTOM, "PHANTOM2", 25, 6),
    (HATCH, "Continuous", 25, 8),
    (DIM, "Continuous", 25, 7),
    (GDT, "Continuous", 25, 7),
    (SURF, "Continuous", 25, 7),
    (TEXT, "Continuous", 25, 7),
    (FRAME_THICK, "Continuous", 50, 7),
    (FRAME_THIN, "Continuous", 25, 7),
    (BALLOON, "Continuous", 25, 7),
]


def _fmt(v: float) -> str:
    if isinstance(v, int):
        return str(v)
    return f"{float(v):.6f}".rstrip("0").rstrip(".") or "0"


def _pair(code: int, value) -> str:
    return f"{code}\n{value}\n"


def _write_json(path: Path, data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _write_fake_dwg(path: Path, tag: str = "SYNTHETIC") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = b"AC1032" + (f"GB-SYNTHETIC-DWG-{tag}".encode("ascii")).ljust(64, b"\x00")
    path.write_bytes(payload)
    return path


class SheetBuilder:
    """Builds a paired ASCII DXF + layered 1:1 vector PDF (+ optional fake DWG)."""

    def __init__(self, paper: str, code: str, *, title: str = "合成测试图", scale: str = "1:1",
                 use_shx_annot: bool = False):
        self.paper = paper
        self.code = code
        self.title = title
        self.scale = scale
        self.use_shx_annot = use_shx_annot
        w, h, a, c, tb_h = PAPER_SPECS[paper]
        self.w, self.h, self.a, self.c, self.tb_h = w, h, a, c, tb_h
        self._next_handle = 0x100
        self.entities: list[str] = []
        self.blocks: list[tuple[str, list[str]]] = []
        self.label_boxes: dict[str, list[float]] = {}
        self.doc = fitz.open()
        self.page = self.doc.new_page(width=w * MM, height=h * MM)
        self.ocgs = {name: self.doc.add_ocg(name) for name, *_ in LAYERS}
        self._draw_frame_and_titleblock()

    def _h(self, fixed: str | None = None) -> str:
        if fixed is not None:
            return fixed.upper()
        self._next_handle += 1
        return f"{self._next_handle:X}"

    def _pt(self, x: float, y: float) -> fitz.Point:
        return fitz.Point(x * MM, (self.h - y) * MM)

    def _emit_dxf(self, kind: str, pairs: list[tuple[int, object]], handle: str | None = None) -> str:
        h = self._h(handle)
        buf = [_pair(0, kind), _pair(5, h)]
        for k, v in pairs:
            buf.append(_pair(k, v))
        self.entities.append("".join(buf))
        return h

    def _pdf_line(self, p1, p2, layer: str, width_mm: float = 0.25, dashed: bool = False):
        kw = dict(color=(0, 0, 0), width=max(0.4, width_mm * MM), oc=self.ocgs[layer])
        if dashed:
            kw["dashes"] = "[4 2] 0"
        self.page.draw_line(self._pt(*p1), self._pt(*p2), **kw)

    def _pdf_rect(self, x0, y0, x1, y1, layer: str, width_mm: float = 0.25):
        r = fitz.Rect(self._pt(x0, y1), self._pt(x1, y0))
        self.page.draw_rect(r, color=(0, 0, 0), width=max(0.4, width_mm * MM), oc=self.ocgs[layer])

    def _pdf_circle(self, cx, cy, r, layer: str, width_mm: float = 0.5):
        self.page.draw_circle(self._pt(cx, cy), r * MM, color=(0, 0, 0),
                              width=max(0.4, width_mm * MM), oc=self.ocgs[layer])

    def _pdf_text(self, x, y, text: str, height_mm: float = 2.5, *, center: bool = False):
        fs = max(3.5, height_mm * MM * 0.95)
        if center:
            tx = x - len(text) * height_mm * 0.24
            ty = y - height_mm * 0.32
        else:
            tx, ty = x, y
        self.page.insert_text(self._pt(tx, ty), text, fontsize=fs, color=(0, 0, 0))

    def _draw_frame_and_titleblock(self):
        w, h, a, c, tb_h = self.w, self.h, self.a, self.c, self.tb_h
        self.add_rect(0, 0, w, h, FRAME_THIN, draw_pdf=True)
        self.add_rect(a, c, w - c, h - c, FRAME_THICK, draw_pdf=True)
        tx0, ty0, tx1, ty1 = w - c - 180.0, c, w - c, c + tb_h
        self.add_rect(tx0, ty0, tx1, ty1, FRAME_THICK, draw_pdf=True)
        # Dividers
        self.add_line((tx0 + 80, ty0), (tx0 + 80, ty1), FRAME_THIN)
        self.add_line((tx0 + 130, ty0), (tx0 + 130, ty1), FRAME_THIN)
        if tb_h == 32.0:
            self.add_line((tx0 + 130, ty0 + 8), (tx1, ty0 + 8), FRAME_THIN)
            self.add_line((tx0 + 130, ty0 + 24), (tx1, ty0 + 24), FRAME_THIN)
            id_y = ty0 + 4.0
            title_y = ty0 + 16.0
        else:
            self.add_line((tx0 + 130, ty0 + 16), (tx1, ty0 + 16), FRAME_THIN)
            self.add_line((tx0 + 130, ty0 + 38), (tx1, ty0 + 38), FRAME_THIN)
            id_y = ty0 + 8.0
            title_y = ty0 + 27.0
        # Centering marks
        mx, my = w / 2.0, h / 2.0
        self.add_line((mx, h), (mx, h - c - 5.0), FRAME_THICK)
        self.add_line((w, my), (w - c - 5.0, my), FRAME_THICK)
        self.add_line((a - 5.0, my), (a + 5.0, my), FRAME_THICK)
        self.add_line((mx, 0.0), (mx, c if tx0 <= mx <= tx1 else c + 5.0), FRAME_THICK)
        # Drawing number and title inside title block
        self.add_mtext(self.code, (tx0 + 155.0, id_y), height=3.5, layer=TEXT, attach=5,
                       pdf_center=True, force_pdf=True)
        self.add_mtext(self.title, (tx0 + 155.0, title_y), height=3.5, layer=TEXT, attach=5,
                       pdf_center=True, force_pdf=False)
        self.add_mtext(self.scale, (tx0 + 100.0, ty0 + (20.0 if tb_h == 32.0 else 27.5)),
                       height=2.5, layer=TEXT, attach=5, pdf_center=True, force_pdf=False)

    def add_line(self, p1, p2, layer=OUTLINE, *, linetype: str | None = None,
                 ltscale: float | None = None, handle: str | None = None,
                 draw_pdf: bool = True, extra_tags: list[tuple[int, object]] | None = None) -> str:
        tags: list[tuple[int, object]] = [
            (8, layer),
            (10, _fmt(p1[0])), (20, _fmt(p1[1])), (30, 0),
            (11, _fmt(p2[0])), (21, _fmt(p2[1])), (31, 0),
        ]
        if linetype:
            tags.append((6, linetype))
        if ltscale is not None:
            tags.append((48, _fmt(ltscale)))
        if extra_tags:
            tags.extend(extra_tags)
        h = self._emit_dxf("LINE", tags, handle=handle)
        if draw_pdf:
            lw = 0.5 if layer in (OUTLINE, FRAME_THICK) else 0.25
            self._pdf_line(p1, p2, layer, lw, dashed=(layer == HIDDEN))
        return h

    def add_rect(self, x0, y0, x1, y1, layer=OUTLINE, *, handle: str | None = None,
                 draw_pdf: bool = True) -> str:
        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        h = self.add_poly(pts, closed=True, layer=layer, handle=handle, draw_pdf=False)
        if draw_pdf:
            lw = 0.5 if layer in (OUTLINE, FRAME_THICK) else 0.25
            self._pdf_rect(x0, y0, x1, y1, layer, lw)
        return h

    def add_poly(self, pts, *, closed: bool = False, layer=OUTLINE, handle: str | None = None,
                 draw_pdf: bool = True, extra_tags: list[tuple[int, object]] | None = None) -> str:
        tags: list[tuple[int, object]] = [(8, layer), (90, len(pts)), (70, 1 if closed else 0)]
        for x, y in pts:
            tags.extend([(10, _fmt(x)), (20, _fmt(y))])
        if extra_tags:
            tags.extend(extra_tags)
        h = self._emit_dxf("LWPOLYLINE", tags, handle=handle)
        if draw_pdf and len(pts) >= 2:
            lw = 0.5 if layer in (OUTLINE, FRAME_THICK) else 0.25
            seq = list(pts) + ([pts[0]] if closed else [])
            for a, b in zip(seq, seq[1:]):
                self._pdf_line(a, b, layer, lw)
        return h

    def add_circle(self, cx, cy, r, layer=OUTLINE, *, handle: str | None = None,
                   draw_pdf: bool = True) -> str:
        tags = [(8, layer), (10, _fmt(cx)), (20, _fmt(cy)), (30, 0), (40, _fmt(r))]
        h = self._emit_dxf("CIRCLE", tags, handle=handle)
        if draw_pdf:
            lw = 0.5 if layer == OUTLINE else 0.25
            self._pdf_circle(cx, cy, r, layer, lw)
        return h

    def add_solid(self, p0, p1, p2, p3=None, layer=BALLOON, *, handle: str | None = None,
                  draw_pdf: bool = True) -> str:
        if p3 is None:
            p3 = p2
        tags = [
            (8, layer),
            (10, _fmt(p0[0])), (20, _fmt(p0[1])), (30, 0),
            (11, _fmt(p1[0])), (21, _fmt(p1[1])), (31, 0),
            (12, _fmt(p2[0])), (22, _fmt(p2[1])), (32, 0),
            (13, _fmt(p3[0])), (23, _fmt(p3[1])), (33, 0),
        ]
        h = self._emit_dxf("SOLID", tags, handle=handle)
        if draw_pdf:
            # Draw triangle or quad (SOLID order p0, p1, p3, p2 for boundary)
            pts = [p0, p1, p2] if p2 == p3 else [p0, p1, p3, p2]
            self.page.draw_polyline([self._pt(*p) for p in pts] + [self._pt(*pts[0])],
                                    color=(0, 0, 0), fill=(0, 0, 0), width=0.1, oc=self.ocgs[layer])
        return h

    def add_mtext(self, text: str, pos, height: float = 2.5, *, layer=TEXT, attach: int = 5,
                  handle: str | None = None, pdf_center: bool = True, force_pdf: bool = False,
                  record_box: bool = True) -> str:
        tags = [
            (8, layer), (7, "GB_FS"),
            (10, _fmt(pos[0])), (20, _fmt(pos[1])), (30, 0),
            (40, _fmt(height)), (71, attach), (1, text),
        ]
        h = self._emit_dxf("MTEXT", tags, handle=handle)
        if record_box:
            w = max(2.0, len(text) * height * 0.55)
            if attach in (7, 8, 9):
                y0, y1 = pos[1], pos[1] + height * 1.2
            elif attach in (1, 2, 3):
                y0, y1 = pos[1] - height * 1.2, pos[1]
            else:
                y0, y1 = pos[1] - height * 0.6, pos[1] + height * 0.6
            self.label_boxes[h] = [
                round(pos[0] - w / 2.0, 4),
                round(y0, 4),
                round(pos[0] + w / 2.0, 4),
                round(y1, 4),
            ]
        if force_pdf:
            self._pdf_text(pos[0], pos[1], text, height, center=pdf_center)
        return h

    def add_hatch_rect(self, x0, y0, x1, y1, *, layer=HATCH, scale: float = 1.0,
                       handle: str | None = None, draw_pdf: bool = True) -> str:
        return self.add_hatch_poly([(x0, y0), (x1, y0), (x1, y1), (x0, y1)],
                                   layer=layer, scale=scale, handle=handle, draw_pdf=draw_pdf)

    def add_hatch_poly(self, pts, *, layer=HATCH, scale: float = 1.0,
                       handle: str | None = None, draw_pdf: bool = True) -> str:
        edges = list(zip(pts, pts[1:] + pts[:1]))
        tags: list[tuple[int, object]] = [
            (8, layer), (2, "ANSI31"), (70, 0), (41, _fmt(scale)),
            (75, 0), (91, 1), (92, 1), (93, len(edges)),
        ]
        for a, b in edges:
            tags.extend([(72, 1), (10, _fmt(a[0])), (20, _fmt(a[1])), (11, _fmt(b[0])), (21, _fmt(b[1]))])
        tags.append((97, 0))
        h = self._emit_dxf("HATCH", tags, handle=handle)
        if draw_pdf:
            # Draw crisp 45-deg hatch strokes inside polygon
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            xlo, xhi, ylo, yhi = min(xs), max(xs), min(ys), max(ys)
            from shapely.geometry import LineString, Polygon
            poly = Polygon(pts)
            step = max(2.5, 3.0 * scale)
            c = ylo - (xhi - xlo)
            while c < yhi + (xhi - xlo):
                seg = LineString([(xlo - 2, c + (xlo - 2) - xlo), (xhi + 2, c + (xhi + 2) - xlo)])
                inter = poly.intersection(seg)
                pieces = getattr(inter, "geoms", [inter])
                for g in pieces:
                    if not g.is_empty and g.geom_type == "LineString" and g.length >= 0.4:
                        a, b = g.coords[0], g.coords[-1]
                        self._pdf_line(a, b, layer, 0.2)
                c += step
        return h

    def add_block(self, name: str, entity_strs: list[str]):
        self.blocks.append((name, entity_strs))

    def add_insert(self, block_name: str, x: float, y: float, scale: float = 1.0,
                   layer: str = OUTLINE, *, handle: str | None = None) -> str:
        tags = [
            (8, layer), (2, block_name),
            (10, _fmt(x)), (20, _fmt(y)), (30, 0),
            (41, _fmt(scale)), (42, _fmt(scale)), (43, _fmt(scale)),
            (50, 0), (210, 0), (220, 0), (230, 1),
        ]
        return self._emit_dxf("INSERT", tags, handle=handle)

    def add_linear_dim(self, p1, p2, loc, measured: float, *, angle_deg: float = 0.0,
                       override: str = "", omit_group42: bool = False,
                       handle: str | None = None, shx_annot_text: str | None = None,
                       block_name: str | None = None, block_entities: list[str] | None = None,
                       extra_tags: list[tuple[int, object]] | None = None) -> str:
        tags: list[tuple[int, object]] = [
            (8, DIM), (3, "GB_DIM"), (70, 0),
            (10, _fmt(loc[0])), (20, _fmt(loc[1])), (30, 0),
            (11, _fmt((p1[0] + p2[0]) / 2.0 if angle_deg == 0 else loc[0] - 2.0)),
            (21, _fmt(loc[1] + 2.0 if angle_deg == 0 else (p1[1] + p2[1]) / 2.0)),
            (31, 0),
            (13, _fmt(p1[0])), (23, _fmt(p1[1])), (33, 0),
            (14, _fmt(p2[0])), (24, _fmt(p2[1])), (34, 0),
            (50, _fmt(angle_deg)),
        ]
        if block_name:
            tags.append((2, block_name))
            self.add_block(block_name, block_entities or [])
        if override:
            tags.append((1, override))
        if not omit_group42:
            tags.append((42, _fmt(measured)))
        if extra_tags:
            tags.extend(extra_tags)
        h = self._emit_dxf("DIMENSION", tags, handle=handle)
        if shx_annot_text is not None:
            # Place visible glyph-scale ink strokes + Square annotation representing AutoCAD SHX text
            ax = loc[0] - 4.0
            ay = loc[1]
            r = fitz.Rect(ax * MM, (self.h - ay - 4.0) * MM, (ax + 8.0) * MM, (self.h - ay + 2.0) * MM)
            self.page.draw_line((r.x0 + 4, r.y0 + 4), (r.x1 - 4, r.y1 - 4), color=(0, 0, 0), width=1.0)
            self.page.draw_line((r.x0 + 4, r.y1 - 4), (r.x0 + 9, r.y0 + 4), color=(0, 0, 0), width=1.0)
            note = self.page.add_rect_annot(r)
            note.set_info(content=shx_annot_text)
            note.update()
        return h

    def add_diametric_dim(self, cx: float, cy: float, r: float, angle_deg: float,
                          measured: float, *, override: str = "", double_arrow: bool = True,
                          mtext_label: str | None = None, handle: str | None = None,
                          block_name: str | None = None, draw_pdf: bool = True) -> str:
        rad = math.radians(angle_deg)
        p1 = (cx + r * math.cos(rad), cy + r * math.sin(rad))
        p2 = (cx - r * math.cos(rad), cy - r * math.sin(rad))
        bname = block_name or f"*D{self._next_handle + 1}"
        b_ents = [
            _pair(0, "LINE") + _pair(5, self._h()) + _pair(8, DIM)
            + _pair(10, _fmt(p1[0])) + _pair(20, _fmt(p1[1])) + _pair(30, 0)
            + _pair(11, _fmt(p2[0])) + _pair(21, _fmt(p2[1])) + _pair(31, 0),
        ]
        # Solid arrows at endpoints
        ux, uy = math.cos(rad), math.sin(rad)
        px, py = -uy, ux

        def tri_pts(tip, sgn):
            bx, by = tip[0] - sgn * 2.5 * ux, tip[1] - sgn * 2.5 * uy
            return [tip, (bx + 0.42 * px, by + 0.42 * py), (bx - 0.42 * px, by - 0.42 * py)]

        arrows = [tri_pts(p1, 1)]
        if double_arrow:
            arrows.append(tri_pts(p2, -1))
        for tri in arrows:
            b_ents.append(
                _pair(0, "SOLID") + _pair(5, self._h()) + _pair(8, DIM)
                + _pair(10, _fmt(tri[0][0])) + _pair(20, _fmt(tri[0][1])) + _pair(30, 0)
                + _pair(11, _fmt(tri[1][0])) + _pair(21, _fmt(tri[1][1])) + _pair(31, 0)
                + _pair(12, _fmt(tri[2][0])) + _pair(22, _fmt(tri[2][1])) + _pair(32, 0)
                + _pair(13, _fmt(tri[2][0])) + _pair(23, _fmt(tri[2][1])) + _pair(33, 0)
            )
        txt = mtext_label if mtext_label is not None else f"%%c{measured:g}"
        tx, ty = cx + (r + 5.0) * ux, cy + (r + 5.0) * uy
        b_ents.append(
            _pair(0, "MTEXT") + _pair(5, self._h()) + _pair(8, DIM) + _pair(7, "GB_FS")
            + _pair(10, _fmt(tx)) + _pair(20, _fmt(ty)) + _pair(30, 0)
            + _pair(40, "2.5") + _pair(71, 5) + _pair(1, txt)
        )
        self.add_block(bname, b_ents)
        tags = [
            (8, DIM), (2, bname), (3, "GB_DIM"), (70, 3),
            (10, _fmt(p1[0])), (20, _fmt(p1[1])), (30, 0),
            (11, _fmt(tx)), (21, _fmt(ty)), (31, 0),
            (15, _fmt(p2[0])), (25, _fmt(p2[1])), (35, 0),
            (42, _fmt(measured)),
        ]
        if override:
            tags.append((1, override))
        h = self._emit_dxf("DIMENSION", tags, handle=handle)
        if draw_pdf:
            self._pdf_line(p1, p2, DIM, 0.25)
            for tri in arrows:
                self.page.draw_polyline([self._pt(*p) for p in tri] + [self._pt(*tri[0])],
                                        color=(0, 0, 0), fill=(0, 0, 0), width=0.05, oc=self.ocgs[DIM])
        return h

    def add_circle_centerlines(self, cx: float, cy: float, r: float, *, overshoot: float = 3.0,
                               short_center: bool = False):
        ext = r + overshoot
        if short_center:
            # Deliberately fragmented short strokes so print_axes rejects long_cross
            for axis in (0, 1):
                for s in (-1, 1):
                    if axis == 0:
                        self._pdf_line((cx + s * 0.5, cy), (cx + s * 1.5, cy), CENTER, 0.25)
                    else:
                        self._pdf_line((cx, cy + s * 0.5), (cx, cy + s * 1.5), CENTER, 0.25)
            self.add_line((cx - ext, cy), (cx + ext, cy), CENTER, ltscale=0.1, draw_pdf=False)
            self.add_line((cx, cy - ext), (cx, cy + ext), CENTER, ltscale=0.1, draw_pdf=False)
        else:
            # Single continuous long-dash stroke across center (~35-45% of total span)
            span = 2.0 * ext
            dash_half = 0.20 * span
            for axis in (0, 1):
                if axis == 0:
                    self.add_line((cx - ext, cy), (cx + ext, cy), CENTER, ltscale=0.25, draw_pdf=False)
                    self._pdf_line((cx - dash_half, cy), (cx + dash_half, cy), CENTER, 0.25)
                    self._pdf_line((cx - ext, cy), (cx - dash_half - 1.0, cy), CENTER, 0.25)
                    self._pdf_line((cx + dash_half + 1.0, cy), (cx + ext, cy), CENTER, 0.25)
                else:
                    self.add_line((cx, cy - ext), (cx, cy + ext), CENTER, ltscale=0.25, draw_pdf=False)
                    self._pdf_line((cx, cy - dash_half), (cx, cy + dash_half), CENTER, 0.25)
                    self._pdf_line((cx, cy - ext), (cx, cy - dash_half - 1.0), CENTER, 0.25)
                    self._pdf_line((cx, cy + dash_half + 1.0), (cx, cy + ext), CENTER, 0.25)

    def _dxf_text(self) -> str:
        out = [
            _pair(0, "SECTION"), _pair(2, "HEADER"),
            _pair(9, "$INSUNITS"), _pair(70, 4),
            _pair(0, "ENDSEC"),
            _pair(0, "SECTION"), _pair(2, "TABLES"),
            # LTYPE table
            _pair(0, "TABLE"), _pair(2, "LTYPE"),
        ]
        for lt in ("Continuous", "HIDDEN2", "CENTER2", "PHANTOM2"):
            out.append(_pair(0, "LTYPE") + _pair(2, lt))
        out.append(_pair(0, "ENDTAB"))
        # LAYER table
        out.append(_pair(0, "TABLE") + _pair(2, "LAYER"))
        for name, lt, lw, col in LAYERS:
            out.append(
                _pair(0, "LAYER") + _pair(2, name) + _pair(70, 0) + _pair(62, col)
                + _pair(6, lt) + _pair(370, lw) + _pair(290, 1)
            )
        out.append(_pair(0, "ENDTAB"))
        # STYLE table
        out.append(_pair(0, "TABLE") + _pair(2, "STYLE"))
        out.append(
            _pair(0, "STYLE") + _pair(5, "2A") + _pair(2, "GB_FS")
            + _pair(3, "gbenor.shx") + _pair(4, "gbcbig.shx") + _pair(41, "0.70")
        )
        out.append(_pair(0, "ENDTAB"))
        # DIMSTYLE table
        out.append(_pair(0, "TABLE") + _pair(2, "DIMSTYLE"))
        out.append(
            _pair(0, "DIMSTYLE") + _pair(2, "GB_DIM")
            + _pair(340, "2A") + _pair(144, "1")
        )
        out.append(_pair(0, "ENDTAB"))
        out.append(_pair(0, "ENDSEC"))
        # BLOCKS section
        out.append(_pair(0, "SECTION") + _pair(2, "BLOCKS"))
        for bname, bents in self.blocks:
            out.append(_pair(0, "BLOCK") + _pair(2, bname) + _pair(10, 0) + _pair(20, 0) + _pair(30, 0))
            out.extend(bents)
            out.append(_pair(0, "ENDBLK"))
        out.append(_pair(0, "ENDSEC"))
        # ENTITIES section
        out.append(_pair(0, "SECTION") + _pair(2, "ENTITIES"))
        out.extend(self.entities)
        out.append(_pair(0, "ENDSEC"))
        out.append(_pair(0, "EOF"))
        return "".join(out)

    def save(self, stem_path: Path, *, with_dwg: bool = True) -> dict[str, Path]:
        stem_path.parent.mkdir(parents=True, exist_ok=True)
        dxf = stem_path.with_suffix(".dxf")
        pdf = stem_path.with_suffix(".pdf")
        dxf.write_text(self._dxf_text(), encoding="utf-8")
        self.doc.save(str(pdf))
        self.doc.close()
        out = {"dxf": dxf, "pdf": pdf}
        if with_dwg:
            dwg = stem_path.with_suffix(".dwg")
            _write_fake_dwg(dwg, tag=self.code)
            out["dwg"] = dwg
        return out


# ---------------------------------------------------------------------------
# 1. Release / Projection / Features / Sections package
# ---------------------------------------------------------------------------

def _segmented_dashes(s: SheetBuilder, x: float, ya: float, yb: float):
    """Emit separate PDF line dashes covering exact [ya, yb] with gaps <= 1.2 mm."""
    span = yb - ya
    n = max(2, int(math.ceil(span / 3.0)))
    gap = 0.8
    dash = (span - gap * (n - 1)) / n
    y = ya
    for i in range(n):
        y2 = yb if i == n - 1 else y + dash
        s._pdf_line((x, y), (x, y2), HIDDEN, 0.25)
        y = y2 + gap


def _build_p01_sheet(drawings_dir: Path) -> tuple[dict, dict, dict]:
    """Synthetic A4 part with through_holes, stacked dim, and missing-cache dim."""
    stem = "GB-P01_SyntheticBracket_A4"
    code = "GB-P01"
    s = SheetBuilder("A4", code, title="合成支架", scale="1:2")
    s.add_rect(100, 100, 140, 150, OUTLINE)
    s.add_rect(180, 100, 220, 150, OUTLINE)
    s.add_circle(250, 74, 5.5, OUTLINE)
    wall_handles = {}
    for view_name, cx in (("front", 120.0), ("A-A", 200.0)):
        for side, x in (("L", cx - 5.5), ("R", cx + 5.5)):
            for idx, (ya, yb) in enumerate(((112.0, 121.0), (123.0, 132.0))):
                h = s.add_line((x, ya), (x, yb), HIDDEN, linetype="HIDDEN2", draw_pdf=False)
                wall_handles[(view_name, side, idx)] = h
                _segmented_dashes(s, x, ya, yb)
    s.add_linear_dim((100, 150), (115, 150), (107.5, 162), 15.0, handle="320")
    s.add_linear_dim((100, 100), (101, 100), (100.5, 92), 1.0, omit_group42=True, handle="321")
    s.add_linear_dim(
        (227.5, 151.75), (240.5, 151.75), (234.0, 164.0), 26.0,
        override=r"<>{\H0.714x;\S+0.1^ 0;}",
        handle="671",
        shx_annot_text="26+0.10",
        extra_tags=[(1070, 144), (1040, 2.0)],
    )
    ann_bbox = [round(v, 2) for v in (next(s.page.annots()).rect * s.page.rotation_matrix)]
    files = s.save(drawings_dir / stem)
    # Build source geometry JSON (parallel planes gap = 25.4 mm -> outside [26.0, 26.1])
    ev_dir = drawings_dir.parent / "evidence"
    ev_dir.mkdir(parents=True, exist_ok=True)
    part_file = ev_dir / "P01_synthetic.step"
    part_file.write_text("ISO-10303-21;\nEND-ISO-10303-21;\n", encoding="utf-8")
    ev_file = ev_dir / "P01_geometry.json"
    _write_json(ev_file, {
        "drawing_no": code,
        "source": part_file.name,
        "sha256": sha(part_file),
        "planes": [
            {"body": 0, "face": 8, "parameters": [0, 0, 1, 0, 0, 0.0], "box_mm": [0, 0, 0, 10, 10, 0]},
            {"body": 0, "face": 18, "parameters": [0, 0, 1, 0, 0, 0.0254], "box_mm": [0, 0, 25.4, 10, 10, 25.4]},
        ],
        "cylinders": [],
    })
    row = {
        "stem": stem,
        "drawing_no": code,
        "mode": "part",
        "paper": "A4",
        "sha256": {f".{ext}": sha(files[ext]) for ext in ("dxf", "pdf", "dwg")},
        "through_holes": [
            {
                "id": "P01-CLAMP",
                "diameter_mm": 5.5,
                "end": {"center": [250, 74], "scale": 2},
                "profiles": [
                    {"view": "front", "axis": "y", "center": 120, "scale": 2, "spans": [[112, 121], [123, 132]]},
                    {"view": "A-A", "axis": "y", "center": 200, "scale": 2, "spans": [[112, 121], [123, 132]]},
                ],
            }
        ],
    }
    crit_entry = {
        "id": "GB-P01/EAR-GAP",
        "drawing_no": code,
        "view": "A–A (1:2)",
        "feature": "Gap between inner faces",
        "source": {
            "evidence": f"evidence/{ev_file.name}",
            "evidence_sha256": sha(ev_file),
            "part": f"evidence/{part_file.name}",
            "part_sha256": sha(part_file),
            "kind": "parallel_planes_z_gap",
            "body": 0,
            "faces": [8, 18],
        },
        "dxf": {
            "path": f"drawings/{files['dxf'].name}",
            "sha256": sha(files["dxf"]),
            "handle": "671",
            "extension_points_mm": [227.5, 151.75, 240.5, 151.75],
            "angle_deg": 0,
            "model_per_paper": 2,
            "nominal_mm": 26,
            "upper_mm": 0.1,
            "lower_mm": 0,
            "kind": "linear_gap",
        },
        "pdf": {
            "path": f"drawings/{files['pdf'].name}",
            "sha256": sha(files["pdf"]),
            "bbox_rotated_pt": ann_bbox,
            "shx_compact": "26+0.10",
            "rotation_deg": 0,
            "page_size_pt": [842, 595],
        },
    }
    return row, crit_entry, {"wall_handles": wall_handles}


def _build_p02_sheet(drawings_dir: Path) -> tuple[dict, dict, dict]:
    """Synthetic A4 flange/ring with circle pattern AND 3-land axial section."""
    stem = "GB-P02_SyntheticFlange_A4"
    code = "GB-P02"
    s = SheetBuilder("A4", code, title="合成法兰环", scale="1:2")
    # Face pattern region: origin=(80, 125), scale=1.0, region=[40, 85, 120, 165]
    ox, oy, sc = 80.0, 125.0, 1.0
    circles = [(0.0, 0.0, 60.0), (0.0, 0.0, 20.0), (20.0, 0.0, 6.0), (-20.0, 0.0, 6.0)]
    for cx, cy, d in circles:
        s.add_circle(ox + cx * sc, oy + cy * sc, d * 0.5 * sc, OUTLINE)
    # Axial section view (3 separated material lands for x in [-30, 30], holes at x=-20, 20 d=6, center bore d=20)
    # Using registration: cut_y=0, origin_xz=[0, 0], paper_origin=[200, 100], x_window=[-30, 30], scale=1.0
    # Model slab z=[0, 20]; material x in [-30, -23], [-17, -10], [10, 17], [23, 30] -> clip to x_window=[0, 30]?
    # Wait: review_section expects EXACTLY 3 material regions inside x_window!
    # So use plate with two holes at x=10 (d=4 -> [8, 12]) and x=20 (d=4 -> [18, 22]) in x_window=[0, 30], z=[0, 10]
    # Paper origin (180, 100), scale=2 -> paper x: [180..196], [204..216], [224..240], z->y: [100..120]
    # (exact 3 lands!)
    pu, pv, psc = 180.0, 100.0, 2.0
    lands = [(0.0, 8.0), (12.0, 18.0), (22.0, 30.0)]
    for a, b in lands:
        s.add_hatch_rect(pu + a * psc, pv, pu + b * psc, pv + 10.0 * psc, scale=1.0)
        s.add_rect(pu + a * psc, pv, pu + b * psc, pv + 10.0 * psc, OUTLINE)
    # Rear edges across the two through holes at x=10 and x=20
    for cx in (10.0, 20.0):
        for z in (0.0, 10.0):
            s.add_line((pu + (cx - 2.0) * psc, pv + z * psc), (pu + (cx + 2.0) * psc, pv + z * psc), OUTLINE)
    s.add_linear_dim((pu, pv), (pu + 30.0 * psc, pv), (pu + 30.0, pv - 12.0), 60.0, handle="330")
    s.add_linear_dim((pu, pv), (pu, pv + 10.0 * psc), (pu - 10.0, pv + 10.0), 20.0, angle_deg=90.0, handle="3C0")
    s.add_linear_dim(
        (68.0, 120.49), (68.0, 135.51), (40.0, 128.0), 15.02,
        angle_deg=90.0,
        override=r"%%c<>{\H0.714x;\S+0.02^ 0;}",
        handle="3EC",
        shx_annot_text="15.02+0.020",
    )
    ann_bbox = [round(v, 2) for v in (next(s.page.annots()).rect * s.page.rotation_matrix)]
    files = s.save(drawings_dir / stem)
    # Build source geometry JSON for axial section recognition (outer r=40, holes at x=10,20 y=0 d=4, z=0..10)
    ev_dir = drawings_dir.parent / "evidence"
    ev_dir.mkdir(parents=True, exist_ok=True)
    part_file = ev_dir / "P02_synthetic.step"
    part_file.write_text("ISO-10303-21;\nEND-ISO-10303-21;\n", encoding="utf-8")
    cyls = [
        {"face": 0, "body": 0, "origin_mm": [0, 0, 5], "axis": [0, 0, 1], "radius_mm": 40.0,
         "box_mm": [-40, -40, 0, 40, 40, 10]},
        {"face": 1, "body": 0, "origin_mm": [10, 0, 5], "axis": [0, 0, 1], "radius_mm": 2.0,
         "box_mm": [8, -2, 0, 12, 2, 10]},
        {"face": 2, "body": 0, "origin_mm": [20, 0, 5], "axis": [0, 0, 1], "radius_mm": 2.0,
         "box_mm": [18, -2, 0, 22, 2, 10]},
    ]
    net_area = math.pi * (40.0 ** 2 - 2 * 2.0 ** 2)
    snapshot = {
        "drawing_no": code,
        "source": part_file.name,
        "sha256": sha(part_file),
        "bodies": 1,
        "planes": [
            {"body": 0, "parameters": [0, 0, 1, 0, 0, 0.0], "area_mm2": net_area, "box_mm": [-40, -40, 0, 40, 40, 0]},
            {"body": 0, "parameters": [0, 0, 1, 0, 0, 0.01], "area_mm2": net_area, "box_mm": [-40, -40, 10, 40, 40, 10]},
        ],
        "cylinders": cyls,
    }
    registration = {
        "cut_y": 0.0,
        "origin_xz": [0.0, 0.0],
        "paper_origin": [pu, pv],
        "x_window": [0.0, 30.0],
        "scale": psc,
        "hole_centers": [10.0, 20.0],
    }
    # Separate critical-dimension snapshot with centered bore face 1 (diameter 15.06)
    crit_ev_file = ev_dir / "P02_bore_geometry.json"
    _write_json(crit_ev_file, {
        "drawing_no": code,
        "source": part_file.name,
        "sha256": sha(part_file),
        "planes": [],
        "cylinders": [
            {"face": 1, "body": 0, "origin_mm": [0.0, 0.0, 5.0], "axis": [0, 0, 1],
             "radius_mm": 7.53, "box_mm": [-7.53, -7.53, 0, 7.53, 7.53, 10]},
        ],
    })
    row = {
        "stem": stem,
        "drawing_no": code,
        "mode": "part",
        "paper": "A4",
        "sha256": {f".{ext}": sha(files[ext]) for ext in ("dxf", "pdf", "dwg")},
        "patterns": [
            {
                "id": "P02-face",
                "origin": [ox, oy],
                "scale": sc,
                "region": [40, 85, 120, 165],
                "circles": [[cx, cy, d] for cx, cy, d in circles],
            }
        ],
    }
    crit_entry = {
        "id": "GB-P02/BORE",
        "drawing_no": code,
        "view": "Left axial (1:1)",
        "feature": "Center bore diameter",
        "source": {
            "evidence": f"evidence/{crit_ev_file.name}",
            "evidence_sha256": sha(crit_ev_file),
            "part": f"evidence/{part_file.name}",
            "part_sha256": sha(part_file),
            "kind": "centered_z_cylinder_diameter",
            "body": 0,
            "faces": [1],
        },
        "dxf": {
            "path": f"drawings/{files['dxf'].name}",
            "sha256": sha(files["dxf"]),
            "handle": "3EC",
            "extension_points_mm": [68.0, 120.49, 68.0, 135.51],
            "angle_deg": 90,
            "model_per_paper": 1,
            "nominal_mm": 15.02,
            "upper_mm": 0.02,
            "lower_mm": 0,
            "kind": "linear_display_diameter",
        },
        "pdf": {
            "path": f"drawings/{files['pdf'].name}",
            "sha256": sha(files["pdf"]),
            "bbox_rotated_pt": ann_bbox,
            "shx_compact": "15.02+0.020",
            "rotation_deg": 0,
            "page_size_pt": [842, 595],
        },
    }
    return row, crit_entry, {"snapshot": snapshot, "registration": registration}


def _build_a01_sheet(drawings_dir: Path) -> dict:
    """Synthetic A3 assembly drawing with BOM, 2 balloons (dot + arrow), and INSERT view block."""
    stem = "GB-A01_SyntheticAssembly_A3"
    code = "GB-A01"
    s = SheetBuilder("A3", code, title="合成装配图", scale="1:2")
    # View block INSERT on 01_粗实线_轮廓
    s.add_block("VIEW_FRONT", [
        _pair(0, "LINE") + _pair(8, OUTLINE)
        + _pair(10, 0) + _pair(20, 0) + _pair(30, 0)
        + _pair(11, 100) + _pair(21, 0) + _pair(31, 0)
    ])
    s.add_insert("VIEW_FRONT", 80.0, 140.0, 2.0, OUTLINE)
    s.add_rect(80, 140, 200, 220, OUTLINE)
    s.add_linear_dim((80, 140), (200, 140), (140, 125), 120.0)
    s._pdf_text(140, 125, "120", 3.5, center=True)
    bom_x_no, bom_x_name, bom_x_qty, bom_y0, bom_pitch = 241.0, 295.0, 335.0, 75.0, 8.5
    s.add_line((235, 61), (235, 92), FRAME_THICK)
    s.add_rect(235, 61, 415, 92, FRAME_THIN)
    s.add_mtext("序号", (bom_x_no, 65.5), height=3.5, layer=TEXT, attach=5)
    s.add_mtext("名称", (bom_x_name, 65.5), height=3.5, layer=TEXT, attach=5)
    s.add_mtext("数量", (bom_x_qty, 65.5), height=3.5, layer=TEXT, attach=5)
    s.add_mtext("材料", (375.0, 65.5), height=3.5, layer=TEXT, attach=5)
    bom_rows = [
        [1, "底座", 1, 110.0, 180.0, "dot"],
        [2, "压板", 2, 165.0, 180.0, "arrow"],
    ]
    for idx, name, qty, tx, ty, marker in bom_rows:
        row_y = bom_y0 + (idx - 1) * bom_pitch
        s.add_mtext(str(idx), (bom_x_no, row_y), height=3.5, layer=TEXT, attach=5)
        s.add_mtext(name, (bom_x_name, row_y), height=3.5, layer=TEXT, attach=5)
        s.add_mtext(str(qty), (bom_x_qty, row_y), height=3.5, layer=TEXT, attach=5)
        bx, by = (100.0, 240.0) if idx == 1 else (180.0, 240.0)
        sx0, sx1 = bx, bx + 15.0
        s.add_line((tx, ty), (sx0, by), BALLOON)
        s.add_line((sx0, by), (sx1, by), BALLOON)
        s.add_mtext(str(idx), (sx0 + 7.5, by + 4.76), height=5.0, layer=BALLOON, attach=5)
        if marker == "dot":
            r = 0.75
            s.add_circle(tx, ty, r, BALLOON)
            for q in range(4):
                a0 = q * math.pi / 2.0
                a1 = (q + 1) * math.pi / 2.0
                am = 0.5 * (a0 + a1)
                # leader_check expects tail = (angle0, angle1, angle_mid)
                s.add_solid(
                    (tx, ty),
                    (tx + r * math.cos(a0), ty + r * math.sin(a0)),
                    (tx + r * math.cos(a1), ty + r * math.sin(a1)),
                    (tx + r * math.cos(am), ty + r * math.sin(am)),
                    BALLOON,
                )
        else:
            # 4.5 x 1.5 mm triangular arrow pointing at (tx, ty) from (bx, by)
            dx, dy = bx - tx, by - ty
            ln = math.hypot(dx, dy)
            ux, uy = dx / ln, dy / ln
            px, py = -uy, ux
            s.add_solid(
                (tx, ty),
                (tx + 4.5 * ux + 0.75 * px, ty + 4.5 * uy + 0.75 * py),
                (tx + 4.5 * ux - 0.75 * px, ty + 4.5 * uy - 0.75 * py),
                None,
                BALLOON,
            )
    files = s.save(drawings_dir / stem)
    return {
        "stem": stem,
        "drawing_no": code,
        "mode": "assembly",
        "paper": "A3",
        "sha256": {f".{ext}": sha(files[ext]) for ext in ("dxf", "pdf", "dwg")},
        "leaders": {
            "rows": bom_rows,
            "bom": [bom_x_no, bom_x_name, bom_x_qty, bom_y0, bom_pitch],
        },
        "view_inserts": {
            "VIEW_FRONT": [80.0, 140.0, 2.0],
        },
    }


def build_release_package(root: Path) -> dict:
    """Create a complete 3-sheet synthetic release package in root."""
    root = Path(root)
    drawings = root / "drawings"
    drawings.mkdir(parents=True, exist_ok=True)
    row_a01 = _build_a01_sheet(drawings)
    row_p01, crit_p01, extra_p01 = _build_p01_sheet(drawings)
    row_p02, crit_p02, extra_p02 = _build_p02_sheet(drawings)
    # Build an alternate revision PDF with the same drawing number (GB-P02) for fingerprint mismatch test
    alt_dir = root / "alt_rev"
    s_alt = SheetBuilder("A4", "GB-P02", title="合成法兰环-旧版", scale="1:2")
    s_alt.add_circle(80, 125, 29.0, OUTLINE)
    alt_pdf = s_alt.save(alt_dir / "GB-P02_OldRev", with_dwg=False)["pdf"]
    manifest = {
        "schema": 1,
        "release": "Synthetic GB/T Regression Release",
        "sheets": [row_a01, row_p01, row_p02],
    }
    manifest_path = _write_json(root / "release_manifest.json", manifest)
    critical = {
        "schema": 1,
        "release": "Synthetic GB/T Regression Release",
        "requirements_source": "Synthetic unit-test tolerances",
        "checks": [crit_p01, crit_p02],
    }
    critical_path = _write_json(root / "critical_dimensions.json", critical)
    pinned_locators = {
        c["id"]: (
            c["drawing_no"], c["view"], c["source"]["kind"],
            tuple(c["source"]["faces"]), c["dxf"]["handle"], c["dxf"]["kind"],
            tuple(c["pdf"]["bbox_rotated_pt"]),
        )
        for c in critical["checks"]
    }
    return {
        "root": root,
        "drawings": drawings,
        "manifest": manifest,
        "manifest_path": manifest_path,
        "critical": critical,
        "critical_path": critical_path,
        "pinned_locators": pinned_locators,
        "alt_p02_pdf": alt_pdf,
        "p01_extra": extra_p01,
        "p02_extra": extra_p02,
    }


# ---------------------------------------------------------------------------
# 2. Sheet scan package (clean GB-N06 + 6-fault GB-N07)
# ---------------------------------------------------------------------------

def build_scan_package(root: Path) -> dict:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    receipt_sheets = []

    # Clean N06: two views, 3 dims, zero conflicts
    s6 = SheetBuilder("A4", "GB-N06", title="干净样图", scale="1:1")
    s6.add_rect(64, 107, 176, 159, OUTLINE)  # front
    s6.add_rect(64, 58, 176, 76, OUTLINE)    # top
    s6.add_linear_dim((64, 159), (176, 159), (120, 175), 112.0,
                      block_name="*D1",
                      block_entities=[
                          _pair(0, "LINE") + _pair(5, s6._h()) + _pair(8, DIM) + _pair(10, 64) + _pair(20, 159) + _pair(30, 0) + _pair(11, 64) + _pair(21, 177) + _pair(31, 0),
                          _pair(0, "LINE") + _pair(5, s6._h()) + _pair(8, DIM) + _pair(10, 176) + _pair(20, 159) + _pair(30, 0) + _pair(11, 176) + _pair(21, 177) + _pair(31, 0),
                          _pair(0, "LINE") + _pair(5, s6._h()) + _pair(8, DIM) + _pair(10, 64) + _pair(20, 175) + _pair(30, 0) + _pair(11, 176) + _pair(21, 175) + _pair(31, 0),
                          _pair(0, "MTEXT") + _pair(5, s6._h()) + _pair(8, DIM) + _pair(7, "GB_FS") + _pair(10, 120) + _pair(20, 178) + _pair(30, 0) + _pair(40, "3.5") + _pair(71, 5) + _pair(1, "112"),
                      ])
    s6.add_linear_dim((64, 107), (64, 159), (48, 133), 52.0, angle_deg=90.0,
                      block_name="*D2",
                      block_entities=[
                          _pair(0, "LINE") + _pair(5, s6._h()) + _pair(8, DIM) + _pair(10, 64) + _pair(20, 107) + _pair(30, 0) + _pair(11, 46) + _pair(21, 107) + _pair(31, 0),
                          _pair(0, "LINE") + _pair(5, s6._h()) + _pair(8, DIM) + _pair(10, 64) + _pair(20, 159) + _pair(30, 0) + _pair(11, 46) + _pair(21, 159) + _pair(31, 0),
                          _pair(0, "LINE") + _pair(5, s6._h()) + _pair(8, DIM) + _pair(10, 48) + _pair(20, 107) + _pair(30, 0) + _pair(11, 48) + _pair(21, 159) + _pair(31, 0),
                          _pair(0, "MTEXT") + _pair(5, s6._h()) + _pair(8, DIM) + _pair(7, "GB_FS") + _pair(10, 44) + _pair(20, 133) + _pair(30, 0) + _pair(40, "3.5") + _pair(71, 5) + _pair(1, "52"),
                      ])
    s6.add_linear_dim((64, 58), (64, 76), (48, 67), 18.0, angle_deg=90.0,
                      block_name="*D3",
                      block_entities=[
                          _pair(0, "LINE") + _pair(5, s6._h()) + _pair(8, DIM) + _pair(10, 64) + _pair(20, 58) + _pair(30, 0) + _pair(11, 46) + _pair(21, 58) + _pair(31, 0),
                          _pair(0, "LINE") + _pair(5, s6._h()) + _pair(8, DIM) + _pair(10, 64) + _pair(20, 76) + _pair(30, 0) + _pair(11, 46) + _pair(21, 76) + _pair(31, 0),
                          _pair(0, "LINE") + _pair(5, s6._h()) + _pair(8, DIM) + _pair(10, 48) + _pair(20, 58) + _pair(30, 0) + _pair(11, 48) + _pair(21, 76) + _pair(31, 0),
                          _pair(0, "MTEXT") + _pair(5, s6._h()) + _pair(8, DIM) + _pair(7, "GB_FS") + _pair(10, 44) + _pair(20, 67) + _pair(30, 0) + _pair(40, "3.5") + _pair(71, 5) + _pair(1, "18"),
                      ])
    f6 = s6.save(root / "GB-N06_Clean_A4")
    receipt_sheets.append({
        "code": "N06",
        "readonly_reopen": True,
        "sha256": {f6[k].name: sha(f6[k]) for k in ("dxf", "pdf", "dwg")},
        "labels": s6.label_boxes,
    })

    # Faulty N07: inject all 6 blind_review.RULES: CROSS, FRAME, OVERLAP, TEXT_LINE, TEXT_TEXT, ZONE
    s7 = SheetBuilder("A4", "GB-N07", title="故障样图", scale="1:1")
    s7.add_rect(64, 107, 176, 159, OUTLINE)
    # 1. FRAME: text outside inner frame (x=22 crosses left border x=25)
    s7.add_mtext("越界文字", (22, 120), height=3.5, layer=TEXT)
    s7.add_mtext("侵入栏内", (140, 20), height=3.5, layer=BALLOON)
    s7.add_mtext("重叠甲", (220, 140), height=3.5, layer=TEXT)
    s7.add_mtext("重叠乙", (221, 140), height=3.5, layer=TEXT)
    s7.add_mtext("被穿文字", (220, 110), height=3.5, layer=TEXT)
    s7.add_line((205, 110), (235, 110), THIN)
    s7.add_line((200, 70), (240, 90), DIM)
    s7.add_line((200, 90), (240, 70), DIM)
    s7.add_line((100, 80), (140, 80), DIM)
    s7.add_line((120, 80), (160, 80), DIM)
    f7 = s7.save(root / "GB-N07_Faults_A4")
    receipt_sheets.append({
        "code": "N07",
        "readonly_reopen": True,
        "sha256": {f7[k].name: sha(f7[k]) for k in ("dxf", "pdf", "dwg")},
        "labels": s7.label_boxes,
    })

    receipt_path = _write_json(root / "native_readback.json", {"sheets": receipt_sheets})
    return {
        "root": root,
        "clean": f6["dxf"],
        "bad": f7["dxf"],
        "receipt_path": receipt_path,
        "receipt": {"sheets": receipt_sheets},
    }


# ---------------------------------------------------------------------------
# 3. Paired exercise package (N08, N09, N10)
# ---------------------------------------------------------------------------

def build_exercise_package(root: Path) -> tuple[dict, str]:
    """Create a complete 3-sheet exercise package passing score_exercise.grade."""
    from blank_sheet import load_answer, prepare
    from sheet_layout import plan

    root = Path(root)
    (root / "public").mkdir(parents=True, exist_ok=True)
    (root / "answers").mkdir(parents=True, exist_ok=True)
    (root / "native").mkdir(parents=True, exist_ok=True)
    (root / "replay" / "native").mkdir(parents=True, exist_ok=True)

    # Single shared clean geometric template, parameterized for N08/N09/N10
    codes = ["N08", "N09", "N10"]
    cases = []
    for idx, code in enumerate(codes):
        front = [70, 112, 180, 162]
        top = [70, 56, 180, 86]
        b1 = [100, 137, 7, 76, "%%c14 深20"]
        b2 = [148, 137, 6, 86, "%%c12 通孔"]
        if code == "N10":
            top = [70, 64, 180, 86]
            b1 = [106, 142, 7, 76, "%%c14 深12"]
            b2 = [148, 142, 6, 72.5, "%%c12 深8.5"]
        key = {
            "code": code,
            "scale": 1,
            "views": [front, top],
            "bores": [b1, b2],
            "sizes": {
                "L": 110,
                "H": 50,
                "T": top[3] - top[1],
                "X1": b1[0] - front[0],
                "X2": front[2] - b2[0],
                "Z": front[3] - b2[1],
            },
        }
        cases.append(key)
        (root / "public" / f"{code}.txt").write_text(f"题号 {code}，比例 1:1。\n", encoding="utf-8")
        # Build matching answer JSON (without rail coords)
        x, y, right, up = front
        _, bottom, _, back = top
        dims = [
            ["L", 1, False, x, bottom, right, bottom, -1],
            ["H", 0, True, x, y, x, up, -1],
            ["T", 1, True, right, bottom, right, back, 1],
            ["X1", 0, False, x, up, b1[0], b1[1] + b1[2] + 3, 1],
            ["X2", 0, False, right, up, b2[0], b2[1] + b2[2] + 3, 1],
            ["Z", 0, True, right, up, b2[0] + b2[2] + 3, b2[1], 1],
        ]
        hidden = []
        axes = []
        circles = []
        notes = []
        for i, (cx, cy, r, end, txt) in enumerate((b1, b2), 1):
            circles.append([cx, cy, r])
            hidden.append([cx - r, bottom, cx - r, end])
            hidden.append([cx + r, bottom, cx + r, end])
            if end < back - 0.01:
                hidden.append([cx - r, end, cx + r, end])
            axes.append([cx - r - 3, cy, cx + r + 3, cy])
            axes.append([cx, cy - r - 3, cx, cy + r + 3])
            axes.append([cx, bottom - 3, cx, end + 3])
            notes.append([cx, cy, r, txt, -1 if i == 1 else 1])
        ans = {"views": [front, top], "circles": circles, "hidden": hidden, "axes": axes, "dims": dims, "notes": notes}
        _write_json(root / "answers" / f"{code}.txt", ans)

    _write_json(root / "key.json", cases)
    (root / "criteria.txt").write_text("Synthetic exercise criteria.\n", encoding="utf-8")
    seal_hashes = {f"public/{c}.txt": sha(root / "public" / f"{c}.txt") for c in codes}
    seal_hashes["key.json"] = sha(root / "key.json")
    seal_hashes["criteria.txt"] = sha(root / "criteria.txt")
    seal_path = _write_json(root / "seal.json", seal_hashes)
    seal = sha(seal_path)

    # Render both native/ (1 short center stroke on N08) and replay/native/ (all good + visual signoff)
    for folder, is_replay in ((root / "native", False), (root / "replay" / "native", True)):
        sheets_rec = []
        visual = {}
        for idx, key in enumerate(cases):
            code = key["code"]
            ans_path = root / "answers" / f"{code}.txt"
            ans = load_answer(ans_path)
            cfg = prepare(ans)
            lay = plan(**cfg)
            assert lay["status"] == "OK", (code, lay)
            s = SheetBuilder("A4", drawing_no(code), title="孔板投影练习", scale="1:1")
            for left, bottom, right, top in ans["views"]:
                s.add_rect(left, bottom, right, top, OUTLINE)
            for cx, cy, r in ans["circles"]:
                s.add_circle(cx, cy, r, OUTLINE)
                short = (not is_replay and idx == 0)
                s.add_circle_centerlines(cx, cy, r, short_center=short)
            for x1, y1, x2, y2 in ans["axes"]:
                if not any(math.dist(((x1 + x2) / 2, (y1 + y2) / 2), (c[0], c[1])) < 0.01 for c in ans["circles"]):
                    s.add_line((x1, y1), (x2, y2), CENTER, linetype="CENTER2")
            for x1, y1, x2, y2 in ans["hidden"]:
                s.add_line((x1, y1), (x2, y2), HIDDEN)
            native_dims = []
            for p in lay["placements"]:
                dim_id = p["id"]
                req = next(rq for rq in cfg["requests"] if rq["id"] == dim_id)
                val = key["sizes"][dim_id]
                ang = 90.0 if req["vertical"] else 0.0
                pa = (p["loc"][0], req["a"][1]) if req["vertical"] else (req["a"][0], p["loc"][1])
                pb = (p["loc"][0], req["b"][1]) if req["vertical"] else (req["b"][0], p["loc"][1])
                bname = f"*D_{dim_id}"
                if req["vertical"]:
                    tx, ty = p["loc"][0] - 2.5, (pa[1] + pb[1]) / 2.0
                else:
                    tx, ty = (pa[0] + pb[0]) / 2.0, p["loc"][1] + 2.5
                bents = [
                    _pair(0, "LINE") + _pair(5, s._h()) + _pair(8, DIM)
                    + _pair(10, _fmt(pa[0])) + _pair(20, _fmt(pa[1])) + _pair(30, 0)
                    + _pair(11, _fmt(pb[0])) + _pair(21, _fmt(pb[1])) + _pair(31, 0),
                    _pair(0, "MTEXT") + _pair(5, s._h()) + _pair(8, DIM) + _pair(7, "GB_FS")
                    + _pair(10, _fmt(tx)) + _pair(20, _fmt(ty)) + _pair(30, 0)
                    + _pair(40, "2.5") + _pair(71, 5) + _pair(1, str(val)),
                ]
                h = s.add_linear_dim(req["a"], req["b"], p["loc"], val, angle_deg=ang,
                                     block_name=bname, block_entities=bents)
                p["handle"] = h
                native_dims.append([h, "AcDbRotatedDimension", val, 1.0, ""])
            for c in lay["callouts"]:
                p_tip, q_bend = c["tip"], c["bend"]
                tail = [q_bend[0] + c["shelf"], q_bend[1]]
                dx, dy = q_bend[0] - p_tip[0], q_bend[1] - p_tip[1]
                ln = math.hypot(dx, dy)
                ux, uy = dx / ln, dy / ln
                px, py = -uy, ux
                arrow_len = 2.5
                half_w = arrow_len / 6.0
                h_l1 = s.add_line(p_tip, q_bend, DIM)
                h_arr = s.add_solid(
                    p_tip,
                    (p_tip[0] + ux * arrow_len + px * half_w, p_tip[1] + uy * arrow_len + py * half_w),
                    (p_tip[0] + ux * arrow_len - px * half_w, p_tip[1] + uy * arrow_len - py * half_w),
                    None,
                    DIM,
                )
                h_l2 = s.add_line(q_bend, tail, DIM)
                l_box, b_box, r_box, _t_box = c["text_box"]
                tx = (l_box + r_box) / 2.0
                ty = b_box
                h_txt = s.add_mtext(c["text"], (tx, ty), height=2.5, layer=DIM, attach=8)
                c["handles"] = [h_l1, h_arr, h_l2, h_txt]
            # Put ratio label in a clean area
            s.add_mtext("1:1", (212, 20), height=2.5, layer=TEXT, attach=5)
            files = s.save(folder / f"{drawing_no(code)}_Plate_A4")
            sheets_rec.append({
                "code": code,
                "readonly_reopen": True,
                "answer_sha256": sha(ans_path),
                "sha256": {files[k].name: sha(files[k]) for k in ("dxf", "pdf", "dwg")},
                "labels": s.label_boxes,
                "dims": native_dims,
                "layout": lay,
            })
            if is_replay:
                visual[code] = {"sha256": sha(files["pdf"]), "accepted": True}
        _write_json(folder / "native_readback.json", {"sheets": sheets_rec})
        if is_replay:
            _write_json(folder / "visual.json", visual)

    # Draft DXF for test_fixed_draft (two views at known coords matching N06-like geometry)
    sd = SheetBuilder("A4", "GB-N06", title="草图", scale="1:1")
    sd.add_rect(64, 107, 176, 159, OUTLINE)
    sd.add_rect(64, 58, 176, 76, OUTLINE)
    draft = sd.save(root / "draft_plate", with_dwg=False)["dxf"]
    return {"root": root, "draft": draft}, seal


# ---------------------------------------------------------------------------
# 4. Views package (N13/N14/N15 pass0/pass1 + analytic n05 cuts)
# ---------------------------------------------------------------------------

def _emit_panel_sheet(folder: Path, trial: dict, check_key: dict, style: dict, source_sha: str) -> dict:
    from projection_choice import choose, decode
    from shapely.geometry import box
    from shapely.ops import unary_union

    code = trial["code"]
    info = choose(trial)
    axis, w, h, d, nx, ny, holes = decode(trial)
    name = info["chosen"][1]
    kind = next(c["kind"] for c in info["candidates"] if c["id"] == name)
    cuts = info["cuts"].get(name, {})

    s = SheetBuilder("A4", drawing_no(code), title="视图决策练习", scale="1:1")
    x0, y0, z0 = 76.0, 116.0, 58.0
    end, high, side = x0 + w, y0 + h, z0 + d
    outline = [(x0, y0), (end, y0)]
    if nx:
        outline.extend([(end, high - ny), (end - nx, high - ny), (end - nx, high)])
    else:
        outline.append((end, high))
    s.add_poly(outline + [(x0, high)], closed=True, layer=OUTLINE)
    s.add_rect(x0, z0, end, side, OUTLINE)
    if nx:
        s.add_line((end - nx, z0), (end - nx, side), OUTLINE)
    if kind != "plain":
        for x, y, sgn in ((42.0, y0 + holes[0]["y"], -1), (219.0, y0 + holes[-1]["y"], 1)):
            s.add_line((x, y), (x + 4.5 * sgn, y), OUTLINE)
            mid = x + 2.25 * sgn
            s.add_line((mid, y + 5.0), (mid, y), THIN)
            s.add_mtext("A", (mid + 2 * sgn, y + 7.0), height=2.5, layer=TEXT)
        if kind != "offset":
            for a, b in zip(holes, holes[1:]):
                s.add_line((x0 + a["x"] + a["outer"] + 3, y0 + a["y"]),
                           (x0 + b["x"] - b["outer"] - 3, y0 + b["y"]), CENTER, linetype="CENTER2")
        for x, a, b in cuts.get("jogs", []):
            sgn = 1 if b > a else -1
            s.add_poly([(x0 + x - 4, y0 + a), (x0 + x, y0 + a), (x0 + x, y0 + a + 4 * sgn)], layer=OUTLINE)
            s.add_poly([(x0 + x, y0 + b - 4 * sgn), (x0 + x, y0 + b), (x0 + x + 4, y0 + b)], layer=OUTLINE)
        s.add_mtext("A-A", (x0 + w / 2, 103.0), height=3.5, layer=TEXT)
    voids = []
    for b in holes:
        bx, by = x0 + b["x"], y0 + b["y"]
        r, R = b["r"], b["outer"]
        bottom, ledge = z0 + b["end"], z0 + b["level"]
        s.add_circle(bx, by, r, OUTLINE)
        if R > r:
            s.add_circle(bx, by, R, OUTLINE)
        s.add_circle_centerlines(bx, by, R)
        if kind == "plain":
            for u in (bx - r, bx + r):
                s.add_line((u, z0), (u, side), HIDDEN, linetype="HIDDEN2")
        else:
            voids.append(box(bx - r, ledge, bx + r, bottom))
            for u in (bx - r, bx + r):
                s.add_line((u, ledge), (u, bottom), OUTLINE)
            if bottom < side:
                s.add_line((bx - r, bottom), (bx + r, bottom), OUTLINE)
            if R > r:
                voids.append(box(bx - R, z0, bx + R, ledge))
                for u in (bx - R, bx + R):
                    s.add_line((u, z0), (u, ledge), OUTLINE)
                s.add_line((bx - R, ledge), (bx + R, ledge), OUTLINE)
    hatches = []
    if voids:
        material = box(x0, z0, end, side).difference(unary_union(voids))
        pieces = sorted(getattr(material, "geoms", [material]), key=lambda g: g.bounds)
        for i, region in enumerate(pieces):
            if style.get("omit_fill") and i == 0:
                continue
            pts = list(region.exterior.coords)[:-1]
            hh = s.add_hatch_poly(pts, scale=1.0)
            hatches.append([hh, round(region.area, 6)])
    native_dims = []

    def add_lin(a, b, loc, val, vert=False, dia=False):
        bname = f"*DL_{s._next_handle + 1}"
        if vert:
            pa, pb = (loc[0], a[1]), (loc[0], b[1])
            tx, ty = loc[0] - 2.2, (a[1] + b[1]) / 2.0
        else:
            pa, pb = (a[0], loc[1]), (b[0], loc[1])
            tx, ty = (a[0] + b[0]) / 2.0, loc[1] + 2.2
        bents = [
            _pair(0, "LINE") + _pair(5, s._h()) + _pair(8, DIM)
            + _pair(10, _fmt(pa[0])) + _pair(20, _fmt(pa[1])) + _pair(30, 0)
            + _pair(11, _fmt(pb[0])) + _pair(21, _fmt(pb[1])) + _pair(31, 0),
            _pair(0, "MTEXT") + _pair(5, s._h()) + _pair(8, DIM) + _pair(7, "GB_FS")
            + _pair(10, _fmt(tx)) + _pair(20, _fmt(ty)) + _pair(30, 0)
            + _pair(40, "2.5") + _pair(71, 5) + _pair(1, f"{val:g}"),
        ]
        if dia:
            ux, uy = 1.0, 0.0
            for tip, sgn in ((pa, -1.0), (pb, 1.0)):
                bx2 = tip[0] - sgn * 2.5 * ux
                tri = [tip, (bx2, tip[1] + 0.42), (bx2, tip[1] - 0.42)]
                bents.append(
                    _pair(0, "SOLID") + _pair(5, s._h()) + _pair(8, DIM)
                    + _pair(10, _fmt(tri[0][0])) + _pair(20, _fmt(tri[0][1])) + _pair(30, 0)
                    + _pair(11, _fmt(tri[1][0])) + _pair(21, _fmt(tri[1][1])) + _pair(31, 0)
                    + _pair(12, _fmt(tri[2][0])) + _pair(22, _fmt(tri[2][1])) + _pair(32, 0)
                    + _pair(13, _fmt(tri[2][0])) + _pair(23, _fmt(tri[2][1])) + _pair(33, 0)
                )
                s.page.draw_polyline([s._pt(*p) for p in tri] + [s._pt(*tri[0])],
                                     color=(0, 0, 0), fill=(0, 0, 0), width=0.05, oc=s.ocgs[DIM])
        ovr = "%%c<>" if dia else ""
        dh = s.add_linear_dim(a, b, loc, val, angle_deg=90.0 if vert else 0.0, override=ovr,
                              block_name=bname, block_entities=bents)
        native_dims.append([dh, "AcDbRotatedDimension", val, 1.0, ovr])

    add_lin((x0, z0), (end, z0), ((x0 + end) / 2, 46.0), w)
    add_lin((x0, z0), (x0, side), (49.0, (z0 + side) / 2), d, True)
    add_lin((x0, y0), (x0, high), (50.0, (y0 + high) / 2), h, True)
    if nx:
        add_lin((end - nx, high), (end, high - ny), (end - nx / 2, high + 12), nx)
        add_lin((end - nx, high), (end, high - ny), (end + 11, high - ny / 2), ny, True)
    diameters = []
    for i, b in enumerate(holes):
        bx, by = x0 + b["x"], y0 + b["y"]
        r, R = b["r"], b["outer"]
        right = (i == 1)
        edge = end if right else x0
        add_lin((edge, high), (bx, by + R + 3), ((edge + bx) / 2, high + 12), abs(bx - edge))
        if kind == "offset" and not right:
            add_lin((x0, y0), (bx - R - 3, by), (63.0, (y0 + by) / 2), b["y"], True)
        elif right or len(holes) == 1:
            start = high if not nx else y0
            add_lin((end, start), (bx + R + 3, by), (end + 12, (start + by) / 2), abs(by - start), True)
        if b["level"]:
            add_lin((bx - R, z0), (bx - R, z0 + b["level"]), (63.0, z0 + b["level"] / 2), b["level"], True)
            add_lin((bx - r, side), (bx + r, side), (bx, 93.0), 2 * r, False, dia=True)
        if b["end"] < d:
            shift = 1 if right else -1
            xx = bx + shift * r
            add_lin((xx, z0), (xx, z0 + b["end"]), (end + 12 if right else 62.0, z0 + b["end"] / 2), b["end"], True)
        ang = (145 if right else 35) + style.get("angle_shift", 0)
        dh = s.add_diametric_dim(bx, by, R, ang, 2 * R, double_arrow=not style.get("drag", False))
        native_dims.append([dh, "AcDbDiametricDimension", 2 * R, 1.0, ""])
        diameters.append(dh)

    files = s.save(folder / f"{drawing_no(code)}_ViewTrial_A4")
    return {
        "code": code,
        "readonly_reopen": True,
        "source_sha256": source_sha,
        "sha256": {files[k].name: sha(files[k]) for k in ("dxf", "pdf", "dwg")},
        "labels": s.label_boxes,
        "dims": native_dims,
        "hatches": hatches,
        "layout": {"main": axis, "kind": kind, "chosen": info["chosen"], "cut": cuts, "diameters": diameters, "style": style},
    }


def _build_analytic_n05_cuts(solid_path: Path) -> list[dict]:
    """Build exact native-format cut JSON records for n05_solid.json using Shapely (no OCP)."""
    from shapely.geometry import Polygon, box
    from shapely.ops import unary_union
    import numpy as np

    # n05_solid: box [0,108]x[-32,32]x[0,48] minus:
    # - oblique cyl (2,0,-24)->(74,0,72) r=10  (dx=72, dz=96 -> 3:4:5 slope, ratio x-z: x=20+0.75*z)
    # - cross cyl (38,-42,24)->(38,42,24) r=6
    # - vert cyl (85,9,-12)->(85,9,60) r=8
    # - slot box [96,116]x[-24,-8]x[-6,54]
    # - sphere center (71,-15,48) r=6
    cuts = []
    # Cut Y0: plane y=0, right=[1,0,0], up=[0,0,1] -> x in [0,108], z in [0,48]
    # Oblique cyl in y=0: centerline x = 20 + 0.75*z, perpendicular half-width = 10/0.8 = 12.5
    plate_y0 = box(0, 0, 108, 48)
    obl_poly = Polygon([(20 - 12.5, 0), (20 + 12.5, 0), (56 + 12.5, 48), (56 - 12.5, 48)])
    # Cross cyl circle at (38, 24) r=6 (approximate with high-res polygon? Wait: use exact AcDbCircle!)
    # Instead of polygonalizing circles, emit exact AcDbLine/AcDbCircle edges matching section_paths.py!
    # For Y0: keep plate minus obl_poly, PLUS circular hole at (38, 24) r=6 (which is inside obl_poly? No! Check!)
    # At z=24, obl center is x=20+18=38, half-width=12.5 -> x in [25.5, 50.5], completely swallows cross cyl (38,24,r=6)!
    # Vert cyl at (85,9) r=8: at y=0, distance from y=9 is 9 > 8 -> does NOT intersect y=0!
    # Slot y in [-24,-8]: does NOT intersect y=0!
    # Sphere (71,-15,48) r=6: at y=0, dist 15 > 6 -> does NOT intersect y=0!
    # So Y0 is EXACTLY two trapezoids with straight edges!
    left_y0 = [(0, 0), (7.5, 0), (43.5, 48), (0, 48)]
    right_y0 = [(32.5, 0), (108, 0), (108, 48), (68.5, 48)]

    def make_line(p1, p2, origin, right, up):
        a = (np.array(origin) + p1[0] * np.array(right) + p1[1] * np.array(up)).tolist()
        b = (np.array(origin) + p2[0] * np.array(right) + p2[1] * np.array(up)).tolist()
        return {"kind": "AcDbLine", "StartPoint": a, "EndPoint": b}

    def loop_edges(pts, origin, right, up):
        return [make_line(a, b, origin, right, up) for a, b in zip(pts, pts[1:] + pts[:1])]

    y0_shape = unary_union([Polygon(left_y0), Polygon(right_y0)])
    cuts.append({
        "label": "Y0",
        "origin": [0.0, 0.0, 0.0],
        "right": [1.0, 0.0, 0.0],
        "up": [0.0, 0.0, 1.0],
        "area": float(y0_shape.area),
        "perimeter": float(y0_shape.length),
        "edges": loop_edges(left_y0, [0, 0, 0], [1, 0, 0], [0, 0, 1])
               + loop_edges(right_y0, [0, 0, 0], [1, 0, 0], [0, 0, 1]),
    })

    # Cut Y-15: plane y=-15, right=[1,0,0], up=[0,0,1] -> x in [0,108], z in [0,48]
    # Oblique cyl y=0 r=10: |y|=15 > 10 -> no hit
    # Cross cyl at (38, 24) r=6 -> exact AcDbCircle!
    # Vert cyl (85,9) r=8: |-15-9|=24 > 8 -> no hit
    # Slot box x in [96,108], y in [-24,-8] -> cuts off x >= 96!
    # Sphere (71,-15,48) r=6 -> exact AcDbArc centered at (71,48) r=6, bottom semicircle pi..2pi!
    # Outer loop CCW: (0,0)->(96,0)->(96,48)->(77,48) -[arc pi->2pi? Wait: 77 is angle 0, 65 is angle pi; go 0 -> -pi clockwise!
    # Better: StartPoint=(65,48), TotalAngle=pi, Center=(71,48), Normal=[0,1,0]? Let's check cross(right, up):
    # right=(1,0,0), up=(0,0,1) -> n = cross(r, u) = (0,-1,0)!
    # With n=(0,-1,0), u=StartPoint-C = (77-71, 0, 48-48) = (6, 0, 0). v = cross(n, u) = (0, 0, -6)!
    # So theta in [0, pi] traces (77, -15, 48) -> (71, -15, 42) -> (65, -15, 48)! Exact bottom semicircle!
    origin_m15 = [0.0, -15.0, 0.0]
    right_m15 = [1.0, 0.0, 0.0]
    up_m15 = [0.0, 0.0, 1.0]
    normal_m15 = [0.0, 1.0, 0.0]
    outer_edges = [
        make_line((0, 0), (96, 0), origin_m15, right_m15, up_m15),
        make_line((96, 0), (96, 48), origin_m15, right_m15, up_m15),
        make_line((96, 48), (77, 48), origin_m15, right_m15, up_m15),
        {
            "kind": "AcDbArc",
            "Center": [71.0, -15.0, 48.0],
            "Normal": normal_m15,
            "Radius": 6.0,
            "StartPoint": [77.0, -15.0, 48.0],
            "EndPoint": [65.0, -15.0, 48.0],
            "TotalAngle": math.pi,
        },
        make_line((65, 48), (0, 48), origin_m15, right_m15, up_m15),
        make_line((0, 48), (0, 0), origin_m15, right_m15, up_m15),
    ]
    circle_edge = {
        "kind": "AcDbCircle",
        "Center": [38.0, -15.0, 24.0],
        "Normal": normal_m15,
        "Radius": 6.0,
    }
    area_m15 = 96.0 * 48.0 - 0.5 * math.pi * 6.0 ** 2 - math.pi * 6.0 ** 2
    perim_m15 = (96.0 + 48.0 + 19.0 + 65.0 + 48.0) + math.pi * 6.0 + math.tau * 6.0
    cuts.append({
        "label": "Y-15",
        "origin": origin_m15,
        "right": right_m15,
        "up": up_m15,
        "area": area_m15,
        "perimeter": perim_m15,
        "edges": outer_edges + [circle_edge],
    })

    # Cut X85: plane x=85, right=[0,1,0], up=[0,0,1] (contains 3-cylinder vertical bore at y=9, r=8)
    # No other cutter reaches x=85 for z in [0, 48] -> two clean rectangles.
    ox85, rx85, ux85 = [85.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]
    p1_x85 = [(-32, 0), (1, 0), (1, 48), (-32, 48)]
    p2_x85 = [(17, 0), (32, 0), (32, 48), (17, 48)]
    x85_shape = unary_union([Polygon(p1_x85), Polygon(p2_x85)])
    cuts.append({
        "label": "X85",
        "origin": ox85,
        "right": rx85,
        "up": ux85,
        "area": float(x85_shape.area),
        "perimeter": float(x85_shape.length),
        "edges": loop_edges(p1_x85, ox85, rx85, ux85) + loop_edges(p2_x85, ox85, rx85, ux85),
    })

    # Cut Z24: plane z=24, right=[1,0,0], up=[0,1,0] (contains 2-cylinder cross bore at x=38, z=24, r=6)
    # Cross bore cuts full vertical channel x in [32, 44], y in [-32, 32]
    # Oblique cyl (38, 0, 24) ellipse semi-axes: a = 10 / 0.8 = 12.5? Wait: slope dx/dz = 0.75, sin(theta) = 0.6, cos(theta) = 0.8 -> dx at fixed z is 10 / 0.8 = 12.5!
    # At x=32 or 44 (|x - 38| = 6), y = ±10 * sqrt(1 - (6 / 12.5)^2)
    a_ell, b_ell = 12.5, 10.0
    dx_cut = 6.0
    t_cut = math.acos(dx_cut / a_ell)  # in (0, pi/2)
    y_cut = b_ell * math.sin(t_cut)
    oz, rz, uz = [0.0, 0.0, 24.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]
    nz = [0.0, 0.0, 1.0]
    # Left piece: box [0, 32] x [-32, 32] minus left half of ellipse (theta from pi - t_cut to pi + t_cut)
    left_z_edges = [
        make_line((0, -32), (32, -32), oz, rz, uz),
        make_line((32, -32), (32, -y_cut), oz, rz, uz),
        {
            "kind": "AcDbEllipse",
            "Center": [38.0, 0.0, 24.0],
            "Normal": nz,
            "MajorAxis": [a_ell, 0.0, 0.0],
            "MinorAxis": [0.0, b_ell, 0.0],
            "StartParameter": math.pi - t_cut,
            "EndParameter": math.pi + t_cut,
            "StartPoint": [38.0 + a_ell * math.cos(math.pi - t_cut), b_ell * math.sin(math.pi - t_cut), 24.0],
            "EndPoint": [38.0 + a_ell * math.cos(math.pi + t_cut), b_ell * math.sin(math.pi + t_cut), 24.0],
        },
        make_line((32, y_cut), (32, 32), oz, rz, uz),
        make_line((32, 32), (0, 32), oz, rz, uz),
        make_line((0, 32), (0, -32), oz, rz, uz),
    ]
    # Right piece: box [44, 108] x [-32, 32] minus slot [96, 108] x [-24, -8], minus right ellipse cap, minus vert cyl (85, 9, r=8)
    right_z_edges = [
        make_line((44, -32), (108, -32), oz, rz, uz),
        make_line((108, -32), (108, -24), oz, rz, uz),
        make_line((108, -24), (96, -24), oz, rz, uz),
        make_line((96, -24), (96, -8), oz, rz, uz),
        make_line((96, -8), (108, -8), oz, rz, uz),
        make_line((108, -8), (108, 32), oz, rz, uz),
        make_line((108, 32), (44, 32), oz, rz, uz),
        make_line((44, 32), (44, y_cut), oz, rz, uz),
        {
            "kind": "AcDbEllipse",
            "Center": [38.0, 0.0, 24.0],
            "Normal": nz,
            "MajorAxis": [a_ell, 0.0, 0.0],
            "MinorAxis": [0.0, b_ell, 0.0],
            "StartParameter": -t_cut,
            "EndParameter": t_cut,
            "StartPoint": [38.0 + a_ell * math.cos(-t_cut), b_ell * math.sin(-t_cut), 24.0],
            "EndPoint": [38.0 + a_ell * math.cos(t_cut), b_ell * math.sin(t_cut), 24.0],
        },
        make_line((44, -y_cut), (44, -32), oz, rz, uz),
        {"kind": "AcDbCircle", "Center": [85.0, 9.0, 24.0], "Normal": nz, "Radius": 8.0},
    ]
    from section_paths import boundary
    from region_paths import assemble
    import numpy as np
    z_paths = [boundary(e, np.array(oz), np.array([rz, uz]), 0.0002) for e in left_z_edges + right_z_edges]
    z_shape = assemble(z_paths)
    cuts.append({
        "label": "Z24",
        "origin": oz,
        "right": rz,
        "up": uz,
        "area": float(z_shape.area),
        "perimeter": float(z_shape.length),
        "edges": left_z_edges + right_z_edges,
    })
    return cuts


def build_views_package(root: Path, base_dir: Path) -> dict:
    """Create pass0/pass1 view-trial package and analytic n05 cuts in root."""
    from _common import read_json
    from panel_review import inspect as inspect_panel

    root = Path(root)
    trials = read_json(base_dir / "references/fixtures/view_trials.json")
    checks = read_json(base_dir / "references/fixtures/view_checks.json")
    parts_path = _write_json(root / "parts.json", trials)
    checks_path = _write_json(root / "checks.json", checks)
    src_sha = sha(parts_path)
    key_sha = sha(checks_path)

    pass0_styles = {"N13": {"drag": True}, "N14": {}, "N15": {"omit_fill": True}}
    pass1_styles = {"N13": {}, "N14": {}, "N15": {}}

    history = []
    latest = {}
    for run_name, style_map in (("pass0", pass0_styles), ("pass1", pass1_styles)):
        folder = root / run_name
        folder.mkdir(parents=True, exist_ok=True)
        sheets = []
        for trial, chk in zip(trials, checks, strict=True):
            if run_name == "pass1" and trial["code"] == "N14":
                continue
            sheets.append(_emit_panel_sheet(folder, trial, chk, style_map[trial["code"]], src_sha))
        receipt = {"PDFSHX": [1, 1], "sheets": sheets}
        _write_json(folder / "native_readback.json", receipt)
        for sh in sheets:
            code = sh["code"]
            dxf = next(folder.glob(f"{drawing_no(code)}_*.dxf"))
            chk = next(c for c in checks if c["code"] == code)
            r = inspect_panel(dxf, chk, receipt, src_sha)
            r.update(run=run_name, dxf=dxf.relative_to(root).as_posix())
            history.append(r)
            latest[code] = r["dxf"]

    outcome = {
        "source_sha256": src_sha,
        "key_sha256": key_sha,
        "history": history,
        "latest": latest,
        "status": "PASS_SCOPED",
    }
    _write_json(root / "outcome.json", outcome)
    cuts = _build_analytic_n05_cuts(base_dir / "references/fixtures/n05_solid.json")
    return {"root": root, "cuts": cuts}
