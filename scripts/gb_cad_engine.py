"""GB/T-compliant AutoCAD COM drawing engine for mechanical part & assembly drawings (v6).

GB/T drafting defaults and references:
- GB/T 14689-2008: Full ISO A-series paper sizes A4 (297x210), A4V (210x297), A3 (420x297),
  A2 (594x420), A1 (841x594), A0 (1189x841) with frames & centering marks
- GB/T 10609.1-2008 & 10609.2-2009: Full 180x56 mm title block (A0-A3) or 180x32 mm A4 simplified
  title block (0.50 outer / 0.25 inner) + ISO 128-3 first-angle symbol + 180 mm bottom-up BOM (6/7-col)
- GB/T 14691-1993: Single GB_FS text style — default gbt_shx (gbenor.shx + gbcbig.shx, WidthFactor=0.70,
  verify on both target viewers) or ttf_fangsong (FangSong, 0.707); dedicated GB_DIM DimStyle
- GB/T 17450-1998 & GB/T 4457.4-2002: Strict 2:1 lineweight ratio (0.50 / 0.25 mm), ByLayer only;
  length-aware HIDDEN2 & CENTER2 scaling so short hidden lines & small-hole centerlines render visibly
- GB/T 1182-2018 & GB/T 17851-2022: Equilateral filled datum triangle (BASE flush on feature/dim line)
  + all 13 ISO/GB/T geometric tolerance symbols with strictly orthogonal leaders
- GB/T 131-2006: Canonical 0-deg (top) and +90-deg CCW (left) surface texture symbols, arrowed-shelf
  canonical symbols for bottom/right faces, removal-required / prohibited / any modes, 1.4x corner mark
- GB/T 4457.5-2013: Native associative HATCH (ANSI31) with inner-loop island support
- GB/T 4458.4-2003, GB/T 4459.1-1995 & GB/T 16675.2-2012: Native linear/aligned/angular/diametric/radial dims,
  double-arrow dim_thread_section(), font-independent vector counterbore/countersink/depth symbols (⌴/⌵/↧),
  exact 3D-interval project_revolved_left_view(), analytic line_circle_y() / tangent_to_circle()
- GB/T 4458.2-2003: Assembly item balloons (single & common fastener-group leaders)
"""
from __future__ import annotations

import math
import time
from collections.abc import Sequence
from pathlib import Path

from cad_environment import AUTOCAD_PROGIDS

Point2D = tuple[float, float] | Sequence[float]

try:
    import pythoncom
    import win32com.client
    from win32com.client import VARIANT
    _COM_ERROR = pythoncom.com_error
except ImportError:
    pythoncom = None
    win32com = None
    VARIANT = None
    _COM_ERROR = ()


def _require_com():
    if pythoncom is None or win32com is None or VARIANT is None:
        raise RuntimeError(
            "AutoCAD COM requires Windows and pywin32 (pip install pywin32)."
        )


def P(x: float, y: float, z: float = 0.0):
    _require_com()
    return VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, [float(x), float(y), float(z)])


def P2(pts):
    _require_com()
    flat = [float(v) for pt in pts for v in pt]
    return VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, flat)


def retry(fn, attempts: int = 60, delay: float = 0.25):
    for n in range(attempts):
        try:
            return fn()
        except _COM_ERROR as e:
            if e.hresult not in (-2147418111, -2147417846) or n == attempts - 1:
                raise
            time.sleep(delay)


def unwrap(v):
    return v._wrapped if isinstance(v, RP) else v


def wrap(v):
    return RP(v) if hasattr(v, "_oleobj_") else v


class RP:
    """Retry proxy for AutoCAD COM busy states."""

    def __init__(self, o):
        object.__setattr__(self, "_wrapped", o)

    def __getattr__(self, name):
        # A late-bound collection can briefly hide Count on cold startup.
        # Retry only the property lookup, never a mutating method body.
        for attempt in range(12):
            try:
                v = retry(lambda: getattr(self._wrapped, name))
                break
            except AttributeError:
                if name != "Count" or attempt == 11:
                    raise
                time.sleep(.25)
        if hasattr(v, "_oleobj_"):
            return RP(v)
        if callable(v):
            if name.startswith(("Add","Open","Save","PlotTo")) or name=="SendCommand":
                # The server may already have acted. Never issue a second creation or save.
                return lambda *a, **k: wrap(v(*[unwrap(x) for x in a], **{x: unwrap(y) for x,y in k.items()}))
            return lambda *a, **k: wrap(
                retry(lambda: v(*[unwrap(x) for x in a], **{x: unwrap(y) for x, y in k.items()}))
            )
        return v

    def __setattr__(self, name, value):
        retry(lambda: setattr(self._wrapped, name, unwrap(value)))

    def __iter__(self):
        for x in self._wrapped:
            yield wrap(x)


def connect_autocad(visible: bool = False):
    """Connect to a running AutoCAD instance or launch one via COM (version-agnostic)."""
    _require_com()
    pythoncom.CoInitialize()
    raw = None
    for progid in AUTOCAD_PROGIDS:
        try:
            raw = win32com.client.GetActiveObject(progid)
            break
        except pythoncom.com_error:
            continue
    if raw is None:
        last_err = None
        for progid in AUTOCAD_PROGIDS:
            try:
                raw = win32com.client.Dispatch(progid)
                break
            except pythoncom.com_error as e:
                last_err = e
        if raw is None:
            raise last_err
    app = RP(raw)
    try:
        app.Visible = visible
    except Exception:
        pass
    for _ in range(60):
        try:
            if app.GetAcadState().IsQuiescent:
                break
        except Exception:
            pass
        time.sleep(0.5)
    return app


from gb_spec import GB_DIAM, GB_CBORE, GB_CSINK, GB_DEPTH, LAYERS, PAPER_SPECS
from drafting_canvas import GBDraftingMixin, BackendCapabilities, checked_hatch, checked_point, valid_radius


import drawing_fonts as fonts


def sanitize_gb_text(text: str, font_profile: str | dict = "gbt_shx") -> str:
    """Normalize engineering symbols using the drawing's lettering settings."""
    return fonts.symbols(text, fonts.resolve(font_profile))


from circle_geometry import line_circle_y as line_circle_y, tangent_to_circle as tangent_to_circle


def _roughness_geometry(val: str, th: float) -> tuple[float, float, float, float]:
    """Return (h1, h2, bar_len, txt_off) in paper mm for a GB/T 131-2006 roughness mark."""
    if th <= 2.6:
        return 2.2, 5.0, max(8.8, len(val) * 1.42 + 1.4), 1.95
    if th <= 3.6:
        return 3.2, 7.6, max(12.6, len(val) * 2.02 + 2.0), 2.85
    return 4.6, 11.0, max(17.5, len(val) * 2.85 + 2.8), 4.05


def compute_unified_roughness_layout(paper: str, a4_compact: bool, val: str) -> dict[str, float]:
    """Compute paper-mm anchor positions for upper-right unified roughness mark without inner-frame overflow."""
    spec = PAPER_SPECS[paper]
    W, H, c = spec["w"], spec["h"], spec["c"]
    compact = bool(a4_compact and paper in ("A4", "A4V"))
    th = 3.5 if compact else 5.0
    h1, h2, bar_len, _ = _roughness_geometry(val, th)
    s3 = math.sqrt(3.0)
    right_margin = 4.0 if compact else 5.0
    x_end = W - c - right_margin
    x_tip = x_end - (h2 / s3) - bar_len
    y_top = H - c - (12.0 if compact else 16.0)
    lbl_gap = 4.5 if compact else 6.0
    x_lbl = x_tip - lbl_gap
    dy_lbl = 3.6 if compact else 5.2
    return {
        "text_h": th,
        "x_lbl": round(x_lbl, 4),
        "y_lbl": round(y_top + dy_lbl, 4),
        "x_tip": round(x_tip, 4),
        "y_tip": round(y_top, 4),
        "x_end": round(x_end, 4),
        "inner_right_x": W - c,
        "right_clearance_mm": round((W - c) - x_end, 4),
    }


def diametric_chord_points(
    center: Point2D, radius: float, angle_deg: float
) -> tuple[tuple[float, float], tuple[float, float]]:
    """Return (ChordPoint, FarChordPoint) so AutoCAD AddDimDiametric extends LeaderLength along +angle_deg."""
    rad = math.radians(angle_deg)
    dx, dy = float(radius) * math.cos(rad), float(radius) * math.sin(rad)
    chord_pt = (float(center[0]) + dx, float(center[1]) + dy)
    far_pt = (float(center[0]) - dx, float(center[1]) - dy)
    return chord_pt, far_pt


class GBDrawing(GBDraftingMixin):
    """High-level GB/T mechanical drawing builder backed by AutoCAD COM ModelSpace."""

    capabilities = BackendCapabilities(native_dimensions=True, native_dwg=True, plotted_pdf=True)

    def __init__(self, app, paper: str = "A4", a4_compact: bool = True,
                 font_profile: str | dict = "gbt_shx", *, font_roles: dict | None = None):
        if paper not in PAPER_SPECS:
            raise ValueError(f"Unsupported paper '{paper}'. Choose from {list(PAPER_SPECS)}")
        self.lettering = fonts.resolve(font_profile)
        self.font_roles = fonts.roles(font_roles)
        self.app = app
        self.paper = paper
        self.font_profile = self.lettering.name
        self.a4_compact = bool(a4_compact and paper in ("A4", "A4V"))
        self.spec = PAPER_SPECS[paper]
        self._layer_objs: dict[str, object] = {}
        self._active_layer: str | None = None
        self._section_keepouts = []
        self._entity_count = 0
        self._t_start = time.perf_counter()
        self._pdfshx_orig: int | None = None
        self._pdfshx_restored: bool = False
        self._closed: bool = False

        # Proportional GB/T 14691 typography & annotation scales
        if self.a4_compact:
            self.dim_txt = 2.5
            self.dim_asz = 2.5
            self.dim_exe = 2.0
            self.dim_gap = 0.8
            self.gdt_h = 5.5
            self.datum_box = 5.5
            self.datum_tri = 3.2
            self.rough_view_h = 2.5
            self.rough_corner_h = 3.5  # Exact 1.4x ratio per GB/T 131-2006!
        else:
            self.dim_txt = 3.5
            self.dim_asz = 3.0
            self.dim_exe = 2.5
            self.dim_gap = 1.0
            self.gdt_h = 7.0
            self.datum_box = 7.0
            self.datum_tri = 4.0
            self.rough_view_h = 3.5
            self.rough_corner_h = 5.0

        if self.lettering.dimension is not None:
            self.dim_txt = self.lettering.dimension
        self.doc = app.Documents.Add("acadiso.dwt")
        try:
            # During startup pywin32 can mask a rejected name lookup as
            # AttributeError. Retry only this read on the returned document.
            for attempt in range(20):
                try:
                    self.ms = self.doc.ModelSpace
                    break
                except AttributeError:
                    if attempt == 19:
                        raise
                    time.sleep(0.1)
            self._init_standards()
        except Exception:
            try:
                self.restore_pdfshx()
            finally:
                try:
                    self.doc.Close(False)
                    self._closed = True
                except Exception:
                    pass
            raise

    def __enter__(self) -> GBDrawing:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            self.restore_pdfshx()
        finally:
            if not self._closed and exc_type is not None:
                try:
                    self.doc.Close(False)
                    self._closed = True
                except Exception:
                    pass

    def _read_pdfshx(self, doc) -> int | None:
        for attempt in range(20):
            try:
                return int(doc.GetVariable("PDFSHX"))
            except Exception as exc:
                hres = getattr(exc, "hresult", None)
                if attempt == 19 or (not isinstance(exc, AttributeError) and hres not in (-2147418111, -2147417846, -2147352567)):
                    return None
                time.sleep(0.25)
        return None

    def _write_pdfshx(self, doc, value: int) -> bool:
        val_i2 = VARIANT(pythoncom.VT_I2, int(value)) if (VARIANT is not None and pythoncom is not None) else int(value)
        for attempt in range(20):
            try:
                try:
                    if not self.app.GetAcadState().IsQuiescent:
                        time.sleep(0.25)
                except Exception:
                    pass
                doc.SetVariable("PDFSHX", val_i2)
                if int(doc.GetVariable("PDFSHX")) == int(value):
                    return True
            except Exception as exc:
                hres = getattr(exc, "hresult", None)
                if attempt == 19 or (not isinstance(exc, AttributeError) and hres not in (-2147418111, -2147417846, -2147352567)):
                    return False
                time.sleep(0.3)
        return False

    def _begin_pdfshx(self):
        self._pdfshx_orig = self._read_pdfshx(self.doc)
        if self._pdfshx_orig is None:
            raise RuntimeError("PDFSHX original value unavailable; export cancelled before changing it")
        if not self._write_pdfshx(self.doc, 2):
            raise RuntimeError("PDFSHX=2 could not be verified")

    def restore_pdfshx(self) -> int | None:
        """Safely restore AutoCAD's original global PDFSHX value before closing the document."""
        if self._pdfshx_restored or self._pdfshx_orig is None or self._closed:
            return self._pdfshx_orig
        if self._write_pdfshx(self.doc, self._pdfshx_orig):
            self._pdfshx_restored = True
            return self._pdfshx_orig
        raise RuntimeError(f"PDFSHX restore failed; check AutoCAD setting (expected {self._pdfshx_orig})")

    def _set_layer(self, layer: str):
        """Switch ActiveLayer only when needed to avoid redundant per-entity COM round-trips."""
        if self._active_layer != layer:
            ly_obj = self._layer_objs.get(layer)
            if ly_obj is None:
                ly_obj = self.doc.Layers.Item(layer)
                self._layer_objs[layer] = ly_obj
            self.doc.ActiveLayer = ly_obj
            self._active_layer = layer

    def _init_standards(self):
        doc = self.doc
        doc.SetVariable("INSUNITS", 4)     # mm
        doc.SetVariable("MEASUREMENT", 1)  # metric
        doc.SetVariable("LUNITS", 2)
        doc.SetVariable("LUPREC", 3)
        doc.SetVariable("LWDISPLAY", 1)
        doc.SetVariable("CELWEIGHT", -1)   # ByLayer for all newly created entities
        doc.SetVariable("LTSCALE", self.spec["ltscale"])
        doc.SetVariable("PSLTSCALE", 0)
        doc.SetVariable("DIMZIN", 8)
        # Export SHX text as clean searchable invisible text (no yellow comment popups in PDF readers,
        # and readable by PyMuPDF page.get_text('dict') for Layer-1 digit occlusion auditing!)
        # Record the user's original PDFSHX so save_and_plot() / context exit restores it safely.
        self._begin_pdfshx()

        # Load HIDDEN2 / CENTER2 / PHANTOM2 from acadiso.lin
        for lt in ("HIDDEN2", "CENTER2", "PHANTOM2"):
            try:
                doc.Linetypes.Item(lt)
            except Exception:
                try:
                    doc.Linetypes.Load(lt, "acadiso.lin")
                except Exception:
                    pass

        for name, ltype, lw, color in LAYERS:
            try:
                ly = doc.Layers.Item(name)
            except Exception:
                ly = doc.Layers.Add(name)
            ly.color = color
            ly.Lineweight = lw
            try:
                ly.Linetype = ltype
            except Exception:
                pass
            self._layer_objs[name] = ly

        # Dimensions always reference GB_FS. Extra roles require an explicit request.
        try:
            sty = doc.TextStyles.Item("GB_FS")
        except Exception:
            sty = doc.TextStyles.Add("GB_FS")
        fonts.configure(sty, self.lettering)
        for role,spec in self.font_roles.items():
            alternate = doc.TextStyles.Add(fonts.ROLE_STYLES[role])
            fonts.configure(alternate,spec)
        doc.ActiveTextStyle = sty

        # Configure active DimStyle variables (GB/T 4458.4-2003)
        doc.SetVariable("DIMTXSTY", "GB_FS")
        doc.SetVariable("DIMTXT", self.dim_txt)
        doc.SetVariable("DIMASZ", self.dim_asz)
        doc.SetVariable("DIMEXE", self.dim_exe)
        doc.SetVariable("DIMEXO", 0.0)
        doc.SetVariable("DIMGAP", self.dim_gap)
        doc.SetVariable("DIMTAD", 1)
        doc.SetVariable("DIMTIH", 0)
        doc.SetVariable("DIMTOH", 0)
        doc.SetVariable("DIMTOFL", 1)
        doc.SetVariable("DIMLWD", -1)
        doc.SetVariable("DIMLWE", -1)
        doc.SetVariable("DIMCLRD", 256)
        doc.SetVariable("DIMCLRE", 256)
        doc.SetVariable("DIMCLRT", 256)
        doc.SetVariable("DIMDEC", 2)
        doc.SetVariable("DIMDSEP", ".")

        # Persist all DIM* variables (especially DIMTXSTY='GB_FS') into a dedicated GB_DIM DimStyle!
        # Without CopyFrom + ActiveDimStyle, acadiso.dwt's ISO-25 locks DIMTXSTY='Standard' (Arial)!
        try:
            dsty = doc.DimStyles.Item("GB_DIM")
        except Exception:
            dsty = doc.DimStyles.Add("GB_DIM")
        dsty.CopyFrom(doc)
        doc.ActiveDimStyle = dsty

        self._set_layer("01_粗实线_轮廓")

    def get_stats(self) -> dict:
        return {
            "paper": self.paper,
            "entities_created": self._entity_count,
            "elapsed_s": round(time.perf_counter() - self._t_start, 2),
        }

    # -------- Primitive Geometry Helpers (strictly ByLayer via ActiveLayer + CELWEIGHT=-1) --------

    def line(self, a, b, layer: str = "01_粗实线_轮廓", ltscale: float | None = None):
        self._set_layer(layer)
        e = self.ms.AddLine(P(*a), P(*b))
        self._entity_count += 1
        if ltscale is not None:
            e.LinetypeScale = float(ltscale)
        elif layer == "03_细虚线_不可见":
            L = math.hypot(b[0] - a[0], b[1] - a[1])
            e.LinetypeScale = round(max(0.14, min(0.55, L / 14.5)), 3)
        elif layer == "04_细点画线_中心":
            L = math.hypot(b[0] - a[0], b[1] - a[1])
            e.LinetypeScale = round(max(0.08, min(0.45, L / 36.0)), 3)
        elif layer == "05_细双点画线_假想":
            L = math.hypot(b[0] - a[0], b[1] - a[1])
            e.LinetypeScale = round(max(0.14, min(0.55, L / 40.0)), 3)
        return e


    def poly(self, pts, closed: bool = False, layer: str = "01_粗实线_轮廓"):
        self._set_layer(layer)
        e = self.ms.AddLightWeightPolyline(P2(pts))
        if closed:
            e.Closed = True
        self._entity_count += 1
        return e


    def circle(self, c, r: float, layer: str = "01_粗实线_轮廓", ltscale: float | None = None):
        c = checked_point(c)
        valid_radius(r)
        self._set_layer(layer)
        e = self.ms.AddCircle(P(*c), float(r))
        self._entity_count += 1
        if ltscale is not None:
            e.LinetypeScale = float(ltscale)
        elif layer == "04_细点画线_中心":
            perim = 2.0 * math.pi * r
            e.LinetypeScale = round(max(0.12, min(0.45, perim / 140.0)), 3)
        elif layer == "03_细虚线_不可见":
            perim = 2.0 * math.pi * r
            e.LinetypeScale = round(max(0.16, min(0.55, perim / 45.0)), 3)
        return e

    def arc(self, c, r: float, a_deg: float, b_deg: float, layer: str = "01_粗实线_轮廓"):
        c = checked_point(c)
        valid_radius(r)
        checked_point((a_deg, b_deg))
        self._set_layer(layer)
        e = self.ms.AddArc(P(*c), float(r), math.radians(a_deg), math.radians(b_deg))
        self._entity_count += 1
        return e

    def solid_tri(self, p1, p2, p3, layer: str):
        self._set_layer(layer)
        e = self.ms.AddSolid(P(*p1), P(*p2), P(*p3), P(*p3))
        self._entity_count += 1
        return e


    # -------- Standard Mechanical Features (Threads, Counterbores, PCD, Keyways, Bearings, Bolts) --------


    def hatch_polygon(self, pts, angle_deg: float = 0.0, scale: float = 1.0,
                      layer: str = "06_剖面线", inner_loops=None):
        """Create native ANSI31 HATCH with optional inner_loops (islands/holes)."""
        pts, inner_loops = checked_hatch(pts, inner_loops, angle_deg, scale)
        outer_ent = self.poly(pts, True, "02_细实线_一般")
        inner_ents = []
        self._set_layer(layer)
        hatch = self.ms.AddHatch(0, "ANSI31", False)
        self._entity_count += 1
        hatch.PatternAngle = math.radians(angle_deg)
        hatch.PatternScale = float(scale)
        outer = VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, [unwrap(outer_ent)])
        hatch.AppendOuterLoop(outer)
        if inner_loops:
            for iloop in inner_loops:
                if isinstance(iloop, tuple) and len(iloop) == 2 and isinstance(iloop[1], (int, float)):
                    # Circle island specified as ((cx, cy), r)
                    ient = self.circle(iloop[0], iloop[1], "02_细实线_一般")
                else:
                    ient = self.poly(iloop, True, "02_细实线_一般")
                inner_ents.append(ient)
                inner_var = VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, [unwrap(ient)])
                hatch.AppendInnerLoop(inner_var)
        hatch.Evaluate()
        outer_ent.Delete()
        for ient in inner_ents:
            ient.Delete()
        return hatch


    def _fmt(self, text: str) -> str:
        return fonts.symbols(text, self.lettering)

    def mtext(self, text: str, xy, height: float | None = None, width: float = 0.0,
              attach: int = 5, layer: str = "10_文字与技术要求", rot_deg: float = 0.0, *, role=None):
        self._set_layer(layer)
        spec = self.lettering if role is None else self.font_roles[role]
        e = self.ms.AddMText(P(*xy), float(width), fonts.symbols(text,spec))
        if role is not None:
            e.StyleName = fonts.ROLE_STYLES[role]
            if e.StyleName != fonts.ROLE_STYLES[role]:
                raise ValueError("note style not confirmed")
        self._entity_count += 1
        e.Height = float(spec.note if height is None else height)
        if attach != 1:
            e.AttachmentPoint = attach
            e.InsertionPoint = P(*xy)
        if abs(rot_deg) > 1e-6:
            e.Rotation = math.radians(rot_deg)
        return e


    # -------- Frame, Centering Marks & Title Block (180x56 for A0-A3; 180x32 for A4/A4V) --------


    # -------- GB/T 4458.4 Native Dimensions (Zero Fake Overrides) --------

    def dim_linear(
        self,
        a: Point2D,
        b: Point2D,
        loc: Point2D,
        scale_denom: float,
        vertical: bool = False,
        text_override: str | None = None,
        precision: int = 2,
        ted: bool = False,
        text_pos: Point2D | None = None,
    ):
        """Create a native GB/T 4458.4 horizontal or vertical rotated linear dimension.

        Args:
            a, b: Measured feature endpoints ``(x, y)`` in paper mm.
            loc: Dimension-line anchor point ``(x, y)`` in paper mm (2-tuple, NOT a scalar).
            scale_denom: Model-to-paper scale denominator (e.g. ``1.0`` for 1:1, ``2.0`` for 1:2, ``0.5`` for 2:1).
            vertical: ``False`` for horizontal dimension, ``True`` for vertical dimension.
            text_override: Optional override text (keep ``<>`` for real nominal, e.g. ``'%%c<>'``).
            precision: Decimal places (default 2; trailing zeros trimmed by DIMZIN=8).
            ted: ``True`` draws theoretically exact dimension frame box.
            text_pos: Optional explicit ``(x, y)`` text position in paper mm.
        """
        if isinstance(loc, (int, float)) or not isinstance(loc, Sequence) or len(loc) < 2:
            raise TypeError(f"dim_linear loc must be a 2D point (x, y), got {loc!r}")
        self._set_layer("07_尺寸标注")
        angle = math.pi / 2.0 if vertical else 0.0
        d = self.ms.AddDimRotated(P(*a), P(*b), P(*loc), angle)
        self._entity_count += 1
        if ted:
            d.TextGap = -abs(self.dim_gap)
        if abs(float(scale_denom) - 1.0) > 1e-6:
            d.LinearScaleFactor = float(scale_denom)
        if precision != 2:
            d.PrimaryUnitsPrecision = precision
        if text_override is not None:
            d.TextOverride = self._fmt(text_override)
        if text_pos is not None:
            d.TextPosition = P(*text_pos)
        d.Update()
        return d

    def measure_dimension_text(self, text, height):
        """Measure plain nominal text in a new working document. Always remove the probe."""
        if not text or not all(ch in "0123456789." for ch in text):
            raise ValueError("expected plain numeric dimension")
        valid_radius(height)
        probe = self.ms.AddMText(P(0., 0.), 0., text)
        try:
            probe.StyleName = "GB_FS"
            probe.Height = float(height)
            probe.Update()
            low, high = probe.GetBoundingBox()
            return high[0]-low[0], high[1]-low[1]
        finally:
            probe.Delete()

    def place_round_dimensions(self, step, views, obstacles, *, budget=20000):
        """Joint A3 flat disk layout on a fresh document. Supply any extra keepouts."""
        from round_layout import place
        return place(self, step, views, obstacles, budget=budget)

    def place_plate_dimensions(self, step, origin, frame, obstacles, scale_denom=1., **options):
        """Place scoped linear plate dimensions only, on a new working document."""
        from plate_layout import place
        return place(self, step, origin, frame, obstacles, scale_denom, **options)

    def plan_linear_dimensions(self, requests, frame, obstacles, *, gap=0.8, budget=20000):
        """Dry run with this template. Pass estimated text envelopes including tolerances."""
        from dimension_layout import plan_dimensions
        if any(req["text_size"][1] < self.dim_txt for req in requests):
            raise ValueError("text envelope below current template height")
        reserved = list(obstacles) + list(getattr(self, "_section_keepouts", ()))
        return plan_dimensions(requests, frame, reserved, gap=gap, budget=budget,
                               text_gap=self.dim_gap, extension=self.dim_exe, arrow=self.dim_asz)

    def place_sheet_annotations(self, frame, obstacles, requests, callouts, scale_denom=1, *,
                                gap=.8, budget=20000, views=()):
        """Joint sheet dry run and native emission on a new working document."""
        from sheet_layout import draw_sheet
        return draw_sheet(self, frame, obstacles, requests, callouts, scale_denom,
                          gap=gap, budget=budget, views=views)

    def draw_section_from_cut(self, cut, offset, scale_denom=1., *, hatch_scale=1.25, chord=.0002):
        """Reconstruct a verified cut and create native material hatches."""
        from section_paths import draw_section
        return draw_section(self, cut, offset, scale_denom, hatch_scale=hatch_scale, chord=chord)

    def place_linear_dimensions(self, requests, frame, obstacles, scale_denom, *, gap=0.8, budget=20000):
        """Plan all before creating native dimensions. Caller supplies a new working drawing."""
        if type(scale_denom) not in (int, float) or not math.isfinite(scale_denom) or scale_denom <= 0:
            raise ValueError("invalid dimension scale")
        plan = self.plan_linear_dimensions(requests, frame, obstacles, gap=gap, budget=budget)
        if plan["status"] != "OK":
            return plan
        for request, placement in zip(requests, plan["placements"], strict=True):
            obj = self.dim_linear(request["a"], request["b"], placement["loc"], scale_denom,
                                  vertical=request["vertical"])
            placement["handle"] = str(obj.Handle)
        return plan

    def dim_thread_section(self, p_left_maj, p_right_maj, loc, scale_denom: float,
                           thread_spec: str, vertical: bool = False, text_pos=None):
        """GB/T 4459.1-1995 compliant double-arrow major-diameter linear dimension for sectioned/profile threads.
        Anchors strictly on the two opposite MAJOR diameter endpoints (thin lines for internal, thick for external)
        and places the dimension OUTSIDE the solid/hatched contour — NEVER a single-arrow callout through hatch!
        """
        return self.dim_linear(
            p_left_maj, p_right_maj, loc, scale_denom=scale_denom,
            vertical=vertical, text_override=thread_spec, precision=0, text_pos=text_pos,
        )

    def dim_aligned(self, a, b, loc, scale_denom: float,
                    text_override: str | None = None, precision: int = 2, ted: bool = False):
        """Native GB/T 4458.4 aligned linear dimension for slanted edges."""
        self._set_layer("07_尺寸标注")
        d = self.ms.AddDimAligned(P(*a), P(*b), P(*loc))
        self._entity_count += 1
        if ted:
            d.TextGap = -abs(self.dim_gap)
        if abs(float(scale_denom) - 1.0) > 1e-6:
            d.LinearScaleFactor = float(scale_denom)
        if precision != 2:
            d.PrimaryUnitsPrecision = precision
        if text_override is not None:
            d.TextOverride = self._fmt(text_override)
        d.Update()
        return d

    def dim_angular(self, vertex, p1, p2, arc_pt, text_override: str | None = None,
                    precision: int = 0, ted: bool = False, text_pos=None):
        """Native GB/T 4458.4 angular dimension (supports TED box via ted=True)."""
        self._set_layer("07_尺寸标注")
        d = self.ms.AddDimAngular(P(*vertex), P(*p1), P(*p2), P(*arc_pt))
        self._entity_count += 1
        if ted:
            d.TextGap = -abs(self.dim_gap)
        d.TextPrecision = precision
        if text_override is not None:
            d.TextOverride = self._fmt(text_override)
        if text_pos is not None:
            d.TextPosition = P(*text_pos)
        d.Update()
        return d

    def dim_radial(self, center, radius: float, angle_deg: float, leader_len: float,
                   scale_denom: float, text_override: str | None = None, precision: int = 2):
        """Native GB/T 4458.4 radial dimension (R) for fillets and arcs."""
        self._set_layer("07_尺寸标注")
        rad = math.radians(angle_deg)
        chord_pt = (center[0] + radius * math.cos(rad), center[1] + radius * math.sin(rad))
        d = self.ms.AddDimRadial(P(*center), P(*chord_pt), float(leader_len))
        self._entity_count += 1
        if abs(float(scale_denom) - 1.0) > 1e-6:
            d.LinearScaleFactor = float(scale_denom)
        if precision != 2:
            d.PrimaryUnitsPrecision = precision
        d.TextOutsideAlign = False
        if text_override is not None:
            d.TextOverride = self._fmt(text_override)
        d.Update()
        return d

    def dim_chamfer(self, edge_pt, bend_pt, size: float, angle_deg: int = 45,
                    count: int = 1, shelf_len: float = 10.0, tail_dir: int = 1):
        """GB/T 4458.4 chamfer callout (e.g. 'C2', '2×C1.5', or '2×30°')."""
        sz = f"{size:g}"
        prefix = f"{count}×" if count > 1 else ""
        txt = f"{prefix}C{sz}" if angle_deg == 45 else f"{prefix}{sz}×{angle_deg}°"
        self.callout(edge_pt, bend_pt, txt, shelf_len=shelf_len, tail_dir=tail_dir)

    def dim_half_diam(self, feature_pt, cl_x: float, dim_y: float, text: str,
                      overshoot_past_cl: float = 4.5, feature_on_right: bool = True,
                      ted: bool = False, text_x: float | None = None):
        """GB/T 4458.4 half-section single-arrow diameter dimension crossing slightly past centerline."""
        ly = "07_尺寸标注"
        clean = self._fmt(text)
        fx, fy = feature_pt
        sgn_y = 1.0 if dim_y >= fy else -1.0
        self.line((fx, fy), (fx, dim_y + sgn_y * self.dim_exe), ly)
        end_x = (cl_x - overshoot_past_cl) if feature_on_right else (cl_x + overshoot_past_cl)
        self.line((end_x, dim_y), (fx, dim_y), ly)
        tail_dir = (-1.0, 0.0) if feature_on_right else (1.0, 0.0)
        self._arrow((fx, dim_y), tail_dir, layer=ly)
        tx = ((end_x + fx) / 2.0) if text_x is None else float(text_x)
        if text_x is not None and feature_on_right and text_x > fx:
            self.line((fx, dim_y), (text_x + 7.5, dim_y), ly)
        elif text_x is not None and (not feature_on_right) and text_x < fx:
            self.line((fx, dim_y), (text_x - 7.5, dim_y), ly)
        dy = (2.6 if "\\S" in clean else 1.8) if self.a4_compact else (3.3 if "\\S" in clean else 2.3)
        self.mtext(clean, (tx, dim_y + dy), height=self.dim_txt, attach=5, layer="10_文字与技术要求")
        if ted:
            tw = max(7.0, len(clean.replace("%%c", "O").replace(GB_DIAM, "O")) * (self.dim_txt * 0.65) + 2.0)
            th = self.dim_txt + 1.4
            self.rect(tx - tw / 2.0, dim_y + dy - th / 2.0, tx + tw / 2.0, dim_y + dy + th / 2.0, ly)

    def dim_diametric(
        self,
        center: Point2D,
        radius: float,
        angle_deg: float,
        leader_len: float,
        scale_denom: float,
        text_override: str | None = None,
        precision: int = 2,
    ):
        """Create a native two-arrow GB/T 4458.4 diametric dimension across a complete circle.

        Args:
            center: Circle center ``(cx, cy)`` in paper mm.
            radius: Circle radius in paper mm (``real_diameter * scale / 2``).
            angle_deg: Outward leader/text ray direction in degrees CCW from ``+X``
                (AutoCAD extends ``leader_len`` outward from ChordPoint along ``+angle_deg``).
            leader_len: Leader extension past the rim along ``angle_deg`` in paper mm (``0`` = auto).
            scale_denom: Model-to-paper scale denominator (e.g. ``1.0`` for 1:1, ``2.0`` for 1:2).
            text_override: Optional override text (e.g. ``'4×<>'``; never drop ``<>``).
            precision: Decimal places (default 2).
        """
        self._set_layer("07_尺寸标注")
        override = fonts.dynamic_override(text_override,self.lettering) if text_override is not None else None
        p1, p2 = diametric_chord_points(center, radius, angle_deg)
        d = self.ms.AddDimDiametric(P(*p1), P(*p2), float(leader_len))
        self._entity_count += 1
        if abs(float(scale_denom) - 1.0) > 1e-6:
            d.LinearScaleFactor = float(scale_denom)
        if precision != 2:
            d.PrimaryUnitsPrecision = precision
        d.TextOutsideAlign = False
        if override is not None:
            d.TextOverride = override
        d.TextPrefix = self.lettering.diameter
        d.Update()
        if d.TextPrefix != self.lettering.diameter:
            raise ValueError("native diameter prefix not confirmed")
        return d

    def dim_small_circle_diam(self, center, radius: float, angle_deg: float, ext_len: float,
                              text: str, shelf_len: float = 18.0, tail_dir: int = 1):
        """GB/T 4458.4-2003 small-circle diameter dimensioning (strictly through exact center)."""
        ly = "07_尺寸标注"
        clean = self._fmt(text)
        rad = math.radians(angle_deg)
        ux, uy = math.cos(rad), math.sin(rad)

        p_near = (center[0] + ux * radius, center[1] + uy * radius)
        p_far = (center[0] - ux * radius, center[1] - uy * radius)

        tail_far = self.dim_asz + 1.8
        p_far_out = (p_far[0] - ux * tail_far, p_far[1] - uy * tail_far)
        self.line(p_far_out, p_far, ly)
        self._arrow(p_far, (-ux, -uy), layer=ly)
        self.line(p_far, p_near, ly)

        bend_pt = (p_near[0] + ux * ext_len, p_near[1] + uy * ext_len)
        self.line(p_near, bend_pt, ly)
        self._arrow(p_near, (ux, uy), layer=ly)

        p_end = (bend_pt[0] + tail_dir * shelf_len, bend_pt[1])
        self.line(bend_pt, p_end, ly)
        tx = (bend_pt[0] + p_end[0]) / 2.0
        dy = (2.6 if "\\S" in clean else 1.8) if self.a4_compact else (3.3 if "\\S" in clean else 2.3)
        self.mtext(clean, (tx, bend_pt[1] + dy), height=self.dim_txt, attach=5, layer="10_文字与技术要求")

    def fmt_asym(self, base: str, upper: str, lower: str) -> str:
        """Format GB/T 4458.5 asymmetric stacked tolerance (consistent diameter & ASCII '-')."""
        b = self._fmt(base)
        u = self._fmt(upper)
        lo = self._fmt(lower)
        return f"{b}{{\\H0.714x;\\S{u}^{lo};}}"

    def fmt_fit(self, base: str, hole_tol: str, shaft_tol: str) -> str:
        """Format GB/T 4458.5 assembly fit notation (e.g. %%c20 H7/f6 -> stacked fraction)."""
        b = self._fmt(base)
        return f"{b}{{\\H0.75x;\\S{hole_tol}/{shaft_tol};}}"

    # -------- GB/T 1182-2018 & GB/T 17851-2022 Datum Symbol (BASE FLUSH ON FEATURE/DIM!) --------

    def datum(
        self,
        attach_pt: Point2D,
        out_dir: Point2D,
        stem_len: float,
        letter: str,
        elbow_dir: Point2D | None = None,
        elbow_len: float = 0.0,
    ):
        """Draw a GB/T 1182-2018 datum symbol (equilateral filled triangle BASE flush on ``attach_pt``).

        Args:
            attach_pt: Contact point ``(x, y)`` on feature outline or extension line in paper mm.
            out_dir: Outward stem direction vector ``(dx, dy)`` (e.g. ``(0, -1)`` downward).
            stem_len: Stem length from ``attach_pt`` in paper mm.
            letter: Datum letter (e.g. ``'A'``, ``'B'``).
            elbow_dir: Optional orthogonal turn direction ``(dx, dy)`` after ``stem_len``.
            elbow_len: Optional orthogonal elbow length in paper mm.
        """
        ux, uy = out_dir
        L = math.hypot(ux, uy)
        ux, uy = ux / L, uy / L
        tx, ty = -uy, ux

        tri_side = self.datum_tri
        tri_h = tri_side * math.sqrt(3.0) / 2.0
        b1 = (attach_pt[0] + tx * (tri_side / 2.0), attach_pt[1] + ty * (tri_side / 2.0))
        b2 = (attach_pt[0] - tx * (tri_side / 2.0), attach_pt[1] - ty * (tri_side / 2.0))
        apex = (attach_pt[0] + ux * tri_h, attach_pt[1] + uy * tri_h)

        self.solid_tri(b1, b2, apex, "08_几何公差与基准")

        box_s = self.datum_box
        p_end = (attach_pt[0] + ux * stem_len, attach_pt[1] + uy * stem_len)
        self.line(apex, p_end, "08_几何公差与基准")

        if elbow_dir is not None and elbow_len > 0.1:
            ex, ey = elbow_dir
            eL = math.hypot(ex, ey)
            ex, ey = ex / eL, ey / eL
            p_box_edge = (p_end[0] + ex * elbow_len, p_end[1] + ey * elbow_len)
            self.line(p_end, p_box_edge, "08_几何公差与基准")
            bx_c = p_box_edge[0] + ex * (box_s / 2.0)
            by_c = p_box_edge[1] + ey * (box_s / 2.0)
        else:
            bx_c = p_end[0] + ux * (box_s / 2.0)
            by_c = p_end[1] + uy * (box_s / 2.0)

        self.rect(bx_c - box_s / 2.0, by_c - box_s / 2.0,
                  bx_c + box_s / 2.0, by_c + box_s / 2.0, "08_几何公差与基准")
        self.mtext(letter, (bx_c, by_c), height=self.dim_txt, attach=5, layer="08_几何公差与基准")

    # -------- GB/T 1182-2018 Orthogonal GD&T Feature Control Frame --------

    def _arrow(self, tip, tail_dir, length: float | None = None, width: float | None = None,
               layer: str = "08_几何公差与基准"):
        if length is None:
            length = self.dim_asz
        if width is None:
            width = length / 3.0
        ux, uy = tail_dir
        L = math.hypot(ux, uy)
        ux, uy = ux / L, uy / L
        nx, ny = -uy, ux
        q1 = (tip[0] + ux * length + nx * (width / 2.0), tip[1] + uy * length + ny * (width / 2.0))
        q2 = (tip[0] + ux * length - nx * (width / 2.0), tip[1] + uy * length - ny * (width / 2.0))
        self.solid_tri(tip, q1, q2, layer)

    def gdt(
        self,
        target_pt: Point2D,
        approach_dir: Point2D,
        first_leg: float,
        horiz_dir: int,
        horiz_leg: float,
        symbol: str,
        tol_text: str,
        datums: Sequence[str] = (),
    ) -> tuple[float, float, float, float]:
        """Draw an orthogonal GB/T 1182-2018 GD&T feature control frame and return its ``(x0, y0, x1, y1)`` box.

        Args:
            target_pt: Arrowhead tip ``(x, y)`` on the controlled feature or extension line.
            approach_dir: Leader departure vector ``(dx, dy)`` from ``target_pt`` (orthogonal, e.g. ``(0, 1)``).
            first_leg: First leader leg length in paper mm.
            horiz_dir: Integer direction ``+1`` (frame extends right) or ``-1`` (frame extends left) — NOT a tuple.
            horiz_leg: Horizontal bend leg length in paper mm (``0.0`` to attach frame directly).
            symbol: One of ``straight``, ``flat``, ``round``, ``cylindricity``, ``profile_line``,
                ``profile_surface``, ``parallel``, ``perp``, ``angularity``, ``runout``,
                ``total_runout``, ``position``, ``coaxial``, ``concentricity``, ``sym``.
            tol_text: Tolerance value text (e.g. ``'0.02'`` or ``'%%c0.05'``).
            datums: Optional sequence of datum reference strings (e.g. ``('A',)`` or ``('A', 'B')``).
        """
        if isinstance(horiz_dir, bool) or not isinstance(horiz_dir, int) or horiz_dir not in (-1, 1):
            raise TypeError(f"gdt horiz_dir must be +1 or -1 (int), got {horiz_dir!r}")
        ux, uy = approach_dir
        L = math.hypot(ux, uy)
        ux, uy = ux / L, uy / L

        self._arrow(target_pt, (ux, uy), layer="08_几何公差与基准")
        p1 = (target_pt[0] + ux * first_leg, target_pt[1] + uy * first_leg)
        self.line(target_pt, p1, "08_几何公差与基准")

        if abs(horiz_leg) > 0.01:
            p2 = (p1[0] + horiz_dir * horiz_leg, p1[1])
            self.line(p1, p2, "08_几何公差与基准")
        else:
            p2 = p1

        H = self.gdt_h
        sc = H / 7.0
        w_sym = H
        clean_tol = self._fmt(tol_text)
        vis_len = len(clean_tol.replace("%%c", "O").replace(GB_DIAM, "O"))
        w_tol = max(round(9.5 * sc, 1), round(vis_len * (1.75 * sc) + 3.0 * sc, 1))
        w_dats = [max(H, round(len(d) * (1.8 * sc) + 3.0 * sc, 1)) for d in datums]
        widths = [w_sym, w_tol] + w_dats
        total_w = sum(widths)

        x_start = p2[0] if horiz_dir > 0 else (p2[0] - total_w)
        y0, y1 = p2[1] - H / 2.0, p2[1] + H / 2.0

        xx = x_start
        for idx, w in enumerate(widths):
            self.rect(xx, y0, xx + w, y1, "08_几何公差与基准")
            cx, cy = xx + w / 2.0, p2[1]
            if idx == 0:
                self._draw_gdt_symbol(cx, cy, symbol, sc=sc)
            elif idx == 1:
                self.mtext(clean_tol, (cx, cy), height=self.dim_txt, attach=5, layer="08_几何公差与基准")
            else:
                self.mtext(datums[idx - 2], (cx, cy), height=self.dim_txt, attach=5, layer="08_几何公差与基准")
            xx += w
        return (x_start, y0, x_start + total_w, y1)

    def _draw_gdt_symbol(self, cx: float, cy: float, symbol: str, sc: float = 1.0):
        ly = "08_几何公差与基准"
        if symbol == "straight":
            self.line((cx - 2.3 * sc, cy), (cx + 2.3 * sc, cy), ly)
        elif symbol == "flat":
            self.poly([(cx - 2.2 * sc, cy - 1.2 * sc), (cx + 1.2 * sc, cy - 1.2 * sc),
                       (cx + 2.2 * sc, cy + 1.2 * sc), (cx - 1.2 * sc, cy + 1.2 * sc)], True, ly)
        elif symbol == "round":
            self.circle((cx, cy), 1.9 * sc, ly)
        elif symbol == "cylindricity":
            self.circle((cx, cy), 1.45 * sc, ly)
            self.line((cx - 2.1 * sc, cy - 1.9 * sc), (cx - 0.9 * sc, cy + 1.9 * sc), ly)
            self.line((cx + 0.9 * sc, cy - 1.9 * sc), (cx + 2.1 * sc, cy + 1.9 * sc), ly)
        elif symbol == "profile_line":
            self.arc((cx, cy - 0.7 * sc), 2.0 * sc, 0.0, 180.0, ly)
        elif symbol == "profile_surface":
            self.arc((cx, cy - 0.8 * sc), 2.0 * sc, 0.0, 180.0, ly)
            self.line((cx - 2.0 * sc, cy - 0.8 * sc), (cx + 2.0 * sc, cy - 0.8 * sc), ly)
        elif symbol == "parallel":
            self.line((cx - 1.6 * sc, cy - 2.0 * sc), (cx - 0.2 * sc, cy + 2.0 * sc), ly)
            self.line((cx + 0.2 * sc, cy - 2.0 * sc), (cx + 1.6 * sc, cy + 2.0 * sc), ly)
        elif symbol == "perp":
            self.line((cx - 2.2 * sc, cy - 1.8 * sc), (cx + 2.2 * sc, cy - 1.8 * sc), ly)
            self.line((cx, cy - 1.8 * sc), (cx, cy + 2.0 * sc), ly)
        elif symbol == "angularity":
            self.line((cx - 2.0 * sc, cy - 1.6 * sc), (cx + 2.1 * sc, cy - 1.6 * sc), ly)
            self.line((cx - 2.0 * sc, cy - 1.6 * sc), (cx + 1.6 * sc, cy + 1.8 * sc), ly)
        elif symbol == "runout":
            self.line((cx - 1.8 * sc, cy - 2.0 * sc), (cx + 1.6 * sc, cy + 1.8 * sc), ly)
            self._arrow((cx + 1.6 * sc, cy + 1.8 * sc), (-3.4, -3.8),
                        length=1.8 * sc, width=0.8 * sc, layer=ly)
        elif symbol == "total_runout":
            self.line((cx - 2.2 * sc, cy - 1.8 * sc), (cx + 0.9 * sc, cy - 1.8 * sc), ly)
            self.line((cx - 2.2 * sc, cy - 1.8 * sc), (cx - 0.6 * sc, cy + 1.8 * sc), ly)
            self._arrow((cx - 0.6 * sc, cy + 1.8 * sc), (-1.6, -3.6),
                        length=1.5 * sc, width=0.7 * sc, layer=ly)
            self.line((cx + 0.9 * sc, cy - 1.8 * sc), (cx + 2.3 * sc, cy + 1.8 * sc), ly)
            self._arrow((cx + 2.3 * sc, cy + 1.8 * sc), (-1.4, -3.6),
                        length=1.5 * sc, width=0.7 * sc, layer=ly)
        elif symbol == "position":
            self.circle((cx, cy), 1.6 * sc, ly)
            self.line((cx - 2.4 * sc, cy), (cx + 2.4 * sc, cy), ly)
            self.line((cx, cy - 2.4 * sc), (cx, cy + 2.4 * sc), ly)
        elif symbol in ("coaxial", "concentricity"):
            self.circle((cx, cy), 2.1 * sc, ly)
            self.circle((cx, cy), 1.1 * sc, ly)
        elif symbol == "sym":
            self.line((cx - 2.3 * sc, cy), (cx + 2.3 * sc, cy), ly)
            self.line((cx - 1.4 * sc, cy + 1.3 * sc), (cx + 1.4 * sc, cy + 1.3 * sc), ly)
            self.line((cx - 1.4 * sc, cy - 1.3 * sc), (cx + 1.4 * sc, cy - 1.3 * sc), ly)
        else:
            raise ValueError(f"Unknown GD&T symbol '{symbol}'")

    # -------- GB/T 131-2006 Direct-On-Surface Texture Symbol (STRICTLY UNMIRRORED!) --------

    def roughness(
        self,
        tip_pt: Point2D,
        val: str,
        face: str = "top",
        remove: bool | None = True,
        text_h: float | None = None,
    ):
        """Draw a GB/T 131-2006 60-degree surface texture symbol (strictly unmirrored canonical 0/+90 deg).

        Args:
            tip_pt: Contact tip ``(x, y)`` on the surface or extension line in paper mm.
            val: Roughness value string (e.g. ``'Ra 3.2'``, ``'Ra 12.5'``).
            face: Surface side ``'top'``, ``'bottom'``, ``'left'``, or ``'right'``.
            remove: ``True`` = material removal required; ``False`` = prohibited; ``None`` = any process.
            text_h: Optional text height override in paper mm (default: template ``rough_view_h``).
        """
        ly = "09_表面结构"
        th = self.rough_view_h if text_h is None else float(text_h)
        h1, h2, bar_len, txt_off = _roughness_geometry(val, th)

        s3 = math.sqrt(3.0)
        x, y = tip_pt

        if face == "top":
            p_short = (x - h1 / s3, y + h1)
            p_mid = (x + h1 / s3, y + h1)
            p_long = (x + h2 / s3, y + h2)
            p_end = (p_long[0] + bar_len, p_long[1])
            self.poly([p_short, (x, y), p_long], False, ly)
            if remove is True:
                self.line(p_short, p_mid, ly)
            elif remove is False:
                r_c = h1 / 3.0
                self.circle((x, y + 2.0 * r_c), r_c, ly)
            self.line(p_long, p_end, ly)
            tx = (p_long[0] + p_end[0]) / 2.0
            self.mtext(val, (tx, p_long[1] - txt_off), height=th, attach=5, layer=ly, rot_deg=0.0)

        elif face == "bottom":
            drop = h2 + 1.4
            shelf_x = 3.8 if th <= 2.6 else 5.2
            self._arrow((x, y), (0.0, -1.0), layer=ly)
            self.line((x, y), (x, y - drop), ly)
            self.line((x, y - drop), (x + shelf_x, y - drop), ly)
            self.roughness((x + shelf_x, y - drop), val, face="top", remove=remove, text_h=th)

        elif face == "left":
            p_short = (x - h1, y - h1 / s3)
            p_mid = (x - h1, y + h1 / s3)
            p_long = (x - h2, y + h2 / s3)
            p_end = (p_long[0], p_long[1] + bar_len)
            self.poly([p_short, (x, y), p_long], False, ly)
            if remove is True:
                self.line(p_short, p_mid, ly)
            elif remove is False:
                r_c = h1 / 3.0
                self.circle((x - 2.0 * r_c, y), r_c, ly)
            self.line(p_long, p_end, ly)
            ty = (p_long[1] + p_end[1]) / 2.0
            self.mtext(val, (p_long[0] + txt_off, ty), height=th, attach=5, layer=ly, rot_deg=90.0)

        elif face == "right":
            lead_x = 5.2 if th <= 2.6 else 7.0
            self._arrow((x, y), (1.0, 0.0), layer=ly)
            self.line((x, y), (x + lead_x, y), ly)
            self.roughness((x + lead_x, y), val, face="top", remove=remove, text_h=th)

    def unified_roughness_corner(self, val: str = "Ra 6.3", remove: bool | None = True):
        """Draw upper-right corner unified roughness mark: 其余 ▽ Ra X (1.4x view size, dynamically fitted inside inner frame)."""
        lay = compute_unified_roughness_layout(self.paper, self.a4_compact, val)
        th = lay["text_h"]
        self.mtext("其余", (lay["x_lbl"], lay["y_lbl"]), height=th, attach=6, layer="09_表面结构")
        self.roughness((lay["x_tip"], lay["y_tip"]), val, face="top", remove=remove, text_h=th)

    # -------- GB/T 324-2008 Fillet Weld Symbol --------

    def weld_fillet(self, joint_pt, bend_pt, leg: int, both_sides: bool = True, tail_dir: int = 1):
        ly = "08_几何公差与基准"
        self.line(joint_pt, bend_pt, ly)
        self._arrow(joint_pt, (bend_pt[0] - joint_pt[0], bend_pt[1] - joint_pt[1]), layer=ly)
        ref_len = 14.0 if self.a4_compact else 18.0
        x0, y0 = bend_pt
        x1 = x0 + tail_dir * ref_len
        self.line((x0, y0), (x1, y0), ly)
        xm = (x0 + x1) / 2.0
        tri_s = 2.8 if self.a4_compact else 3.6
        self.mtext(f"K{leg}", (xm - 2.8, y0 + 1.9), height=self.dim_txt, attach=5, layer=ly)
        self.poly([(xm, y0), (xm, y0 + tri_s), (xm + tri_s, y0)], True, ly)
        if both_sides:
            self.poly([(xm, y0), (xm, y0 - tri_s), (xm + tri_s, y0)], True, ly)

    # -------- GB/T 4458.6 Section Cutting Symbol --------

    def section_cut(self, p_start, p_end, view_dir, letter: str, *, tangent=None, end_tangent=None):
        """Use the local run direction for parallel offset planes, never the diagonal chord."""
        dx, dy = tangent if tangent is not None else (p_end[0]-p_start[0], p_end[1]-p_start[1])
        vx, vy = view_dir
        length, vlen = math.hypot(dx, dy), math.hypot(vx, vy)
        if not (0 < length < math.inf and 0 < vlen < math.inf):
            raise ValueError("invalid section directions")
        ux, uy = dx / length, dy / length
        vx, vy = vx / vlen, vy / vlen
        if tangent is not None and abs(ux*vx + uy*vy) > 1e-8:
            raise ValueError("section tangent must be perpendicular to view direction")

        # Preserve the handedness of the viewing arrow as the last plane turns.
        if end_tangent is not None:
            ex, ey = end_tangent
            norm = math.hypot(ex, ey)
            if tangent is None or not 0 < norm < math.inf:
                raise ValueError("both section tangents required")
            ex, ey = ex/norm, ey/norm
            side = 1 if ux*vy-uy*vx > 0 else -1
        stroke = 4.5 if self.a4_compact else 5.5
        arr_len = 5.0 if self.a4_compact else 6.0
        for pt, sgn in ((p_start, -1.0), (p_end, 1.0)):
            if sgn > 0 and end_tangent is not None:
                ux, uy, vx, vy = ex, ey, -side*ey, side*ex
            p_out = (pt[0] + sgn * ux * stroke, pt[1] + sgn * uy * stroke)
            self.line(pt, p_out, "01_粗实线_轮廓")
            mid = ((pt[0] + p_out[0]) / 2.0, (pt[1] + p_out[1]) / 2.0)
            tail = (mid[0] - vx * arr_len, mid[1] - vy * arr_len)
            self.line(tail, mid, "02_细实线_一般")
            self._arrow(mid, (-vx, -vy), layer="02_细实线_一般")
            lbl = (tail[0] + sgn * ux * 2.0 - vx * 2.0, tail[1] + sgn * uy * 2.0 - vy * 2.0)
            self.mtext(letter, lbl, height=self.dim_txt, attach=5, layer="10_文字与技术要求")
            # Protect both the cut arrow and its label from later dimension planning.
            pad = max(1.5, self.dim_txt * .65)
            half = pad * max(1, len(letter))
            xs, ys = zip(pt, p_out, mid, tail)
            self._section_keepouts.append([min(min(xs)-pad, lbl[0]-half),
                                          min(min(ys)-pad, lbl[1]-pad),
                                          max(max(xs)+pad, lbl[0]+half),
                                          max(max(ys)+pad, lbl[1]+pad)])

    # -------- Callout Leader --------

    def callout(self, tip_pt, bend_pt, text: str, shelf_len: float = 14.0, tail_dir: int = 1,
                text_above: bool = True):
        ly = "07_尺寸标注"
        clean = self._fmt(text)
        self.line(tip_pt, bend_pt, ly)
        self._arrow(tip_pt, (bend_pt[0] - tip_pt[0], bend_pt[1] - tip_pt[1]), layer=ly)
        p_end = (bend_pt[0] + tail_dir * shelf_len, bend_pt[1])
        self.line(bend_pt, p_end, ly)
        tx = (bend_pt[0] + p_end[0]) / 2.0
        gap = 1.0 if self.a4_compact else 1.4
        if text_above:
            self.mtext(clean, (tx, bend_pt[1] + gap), height=self.dim_txt, attach=8, layer="10_文字与技术要求")
        else:
            self.mtext(clean, (tx, bend_pt[1] - gap), height=self.dim_txt, attach=2, layer="10_文字与技术要求")

    def _draw_hole_symbol(self, kind: str, origin_bl, h: float, layer: str = "07_尺寸标注"):
        """Draw font-independent GB/T 16675.2-2012 vector hole symbols (100% immune to CAXA/AutoCAD font differences)."""
        x0, y0 = origin_bl
        if kind == "cbore":  # ⌴ cylindrical counterbore / spotface
            w = h * 1.15
            self.poly([(x0, y0 + h * 0.72), (x0, y0), (x0 + w, y0), (x0 + w, y0 + h * 0.72)], False, layer)
            return w
        if kind == "csink":  # ⌵ 90-deg conical countersink
            w = h * 1.15
            self.poly([(x0, y0 + h * 0.85), (x0 + w / 2.0, y0), (x0 + w, y0 + h * 0.85)], False, layer)
            return w
        if kind == "depth":  # ↧ downward depth arrow
            w = h * 0.85
            xc = x0 + w / 2.0
            self.line((x0, y0 + h * 0.90), (x0 + w, y0 + h * 0.90), layer)
            self.line((xc, y0 + h * 0.90), (xc, y0), layer)
            self.poly([(xc - w * 0.34, y0 + h * 0.34), (xc, y0), (xc + w * 0.34, y0 + h * 0.34)], False, layer)
            return w
        return 0.0

    def callout_circle(self, center, radius: float, bend_pt, text: str,
                       shelf_len: float = 14.0, tail_dir: int = 1, text_above: bool = True):
        """GB/T 16675.2-2012 & GB/T 4458.4 simplified tiny-hole diameter callout:
        leader ray aims STRICTLY toward circle center, and arrowhead tip stops EXACTLY on the
        outer circumference — NEVER piercing inside the circle!
        """
        cx, cy = center
        dx, dy = bend_pt[0] - cx, bend_pt[1] - cy
        L = math.hypot(dx, dy)
        ux, uy = dx / L, dy / L
        tip_pt = (cx + radius * ux, cy + radius * uy)
        self.callout(tip_pt, bend_pt, text, shelf_len=shelf_len, tail_dir=tail_dir, text_above=text_above)

    def callout_counterbore(self, center, outer_r: float, bend_pt, hole_d: str | float,
                            cbore_d: str | float, cbore_depth: str | float,
                            count: int = 1, hole_depth: str | float | None = None,
                            shelf_len: float | None = None, tail_dir: int = 1,
                            symbol_mode: str = "vector"):
        """GB/T 16675.2-2012 standard two-line counterbore / spotface hole callout:
          Line 1: [N×]⌀d [↧h]
          Line 2: ⌴⌀D ↧t
        symbol_mode='vector' (default, 100% CAXA/AutoCAD font-independent!) draws crisp vector ⌴/↧ symbols;
        symbol_mode='gdt' uses gdt TTF/SHX glyphs {\\fgdt;v} and {\\fgdt;x}.
        """
        hd = f"{hole_d:g}" if isinstance(hole_d, (int, float)) else str(hole_d)
        cd = f"{cbore_d:g}" if isinstance(cbore_d, (int, float)) else str(cbore_d)
        ct = f"{cbore_depth:g}" if isinstance(cbore_depth, (int, float)) else str(cbore_depth)
        prefix = f"{count}×" if count > 1 else ""
        slen = shelf_len if shelf_len is not None else (22.0 if self.a4_compact else 28.0)

        if symbol_mode == "gdt":
            line1 = f"{prefix}%%c{hd}"
            if hole_depth is not None:
                hh = f"{hole_depth:g}" if isinstance(hole_depth, (int, float)) else str(hole_depth)
                line1 += f" ↧{hh}"
            line2 = f"⌴%%c{cd} ↧{ct}"
            self.callout_circle(center, outer_r, bend_pt, f"{line1}\\P{line2}", shelf_len=slen, tail_dir=tail_dir)
            return

        cx, cy = center
        dx, dy = bend_pt[0] - cx, bend_pt[1] - cy
        L = math.hypot(dx, dy)
        tip_pt = (cx + outer_r * dx / L, cy + outer_r * dy / L)
        ly = "07_尺寸标注"
        self.line(tip_pt, bend_pt, ly)
        self._arrow(tip_pt, (dx, dy), layer=ly)
        p_end = (bend_pt[0] + tail_dir * slen, bend_pt[1])
        self.line(bend_pt, p_end, ly)

        h = self.dim_txt
        gap = 1.1 if self.a4_compact else 1.5
        x_left = min(bend_pt[0], p_end[0]) + 1.5
        y_l2 = bend_pt[1] + gap
        y_l1 = y_l2 + h * 1.55

        l1_txt = f"{prefix}%%c{hd}"
        self.mtext(l1_txt, (x_left, y_l1), height=h, attach=7, layer="10_文字与技术要求")
        if hole_depth is not None:
            hh = f"{hole_depth:g}" if isinstance(hole_depth, (int, float)) else str(hole_depth)
            x_d1 = x_left + max(6.0, len(l1_txt.replace("%%c", "O")) * h * 0.68) + 1.4
            w_dep = self._draw_hole_symbol("depth", (x_d1, y_l1), h * 0.92, layer=ly)
            self.mtext(hh, (x_d1 + w_dep + 0.6, y_l1), height=h, attach=7, layer="10_文字与技术要求")

        w_cb = self._draw_hole_symbol("cbore", (x_left, y_l2), h * 0.92, layer=ly)
        x_cd = x_left + w_cb + 0.8
        cd_txt = f"%%c{cd}"
        self.mtext(cd_txt, (x_cd, y_l2), height=h, attach=7, layer="10_文字与技术要求")
        ch_w = 0.56 if self.lettering.big else 0.68
        x_dp = x_cd + max(4.8, len(cd_txt.replace("%%c", "O")) * h * ch_w) + 1.4
        w_dp = self._draw_hole_symbol("depth", (x_dp, y_l2), h * 0.92, layer=ly)
        self.mtext(ct, (x_dp + w_dp + 0.6, y_l2), height=h, attach=7, layer="10_文字与技术要求")

    def callout_countersink(self, center, outer_r: float, bend_pt, hole_d: str | float,
                            csink_d: str | float, angle_deg: int = 90, count: int = 1,
                            shelf_len: float | None = None, tail_dir: int = 1,
                            symbol_mode: str = "vector"):
        """GB/T 16675.2-2012 standard two-line conical countersink hole callout:
          Line 1: [N×]⌀d
          Line 2: ⌵⌀D×90°
        """
        hd = f"{hole_d:g}" if isinstance(hole_d, (int, float)) else str(hole_d)
        cd = f"{csink_d:g}" if isinstance(csink_d, (int, float)) else str(csink_d)
        prefix = f"{count}×" if count > 1 else ""
        slen = shelf_len if shelf_len is not None else (24.0 if self.a4_compact else 30.0)
        if symbol_mode == "gdt":
            self.callout_circle(center, outer_r, bend_pt, f"{prefix}%%c{hd}\\P⌵%%c{cd}×{angle_deg}°",
                                shelf_len=slen, tail_dir=tail_dir)
            return
        cx, cy = center
        dx, dy = bend_pt[0] - cx, bend_pt[1] - cy
        L = math.hypot(dx, dy)
        tip_pt = (cx + outer_r * dx / L, cy + outer_r * dy / L)
        ly = "07_尺寸标注"
        self.line(tip_pt, bend_pt, ly)
        self._arrow(tip_pt, (dx, dy), layer=ly)
        p_end = (bend_pt[0] + tail_dir * slen, bend_pt[1])
        self.line(bend_pt, p_end, ly)
        h = self.dim_txt
        gap = 1.1 if self.a4_compact else 1.5
        x_left = min(bend_pt[0], p_end[0]) + 1.5
        y_l2 = bend_pt[1] + gap
        y_l1 = y_l2 + h * 1.55
        self.mtext(f"{prefix}%%c{hd}", (x_left, y_l1), height=h, attach=7, layer="10_文字与技术要求")
        w_cs = self._draw_hole_symbol("csink", (x_left, y_l2), h * 0.92, layer=ly)
        self.mtext(f"%%c{cd}×{angle_deg}°", (x_left + w_cs + 0.8, y_l2), height=h, attach=7, layer="10_文字与技术要求")

    # -------- Assembly BOM (GB/T 10609.2-2009) & Item Leaders (GB/T 4458.2-2003) --------

    def bom_table_gb10609(self, tb_box, rows, row_h: float = 8.0, header_h: float = 10.0,
                          mode: str = "6col"):
        """Draw GB/T 10609.2-2009 180 mm wide bottom-up BOM directly above title block.

        mode='6col': 序号(10) | 代号(40) | 名称(48) | 数量(10) | 材料(28) | 备注(44) = 180 mm
        mode='7col': 序号(8)  | 代号(42) | 名称(42) | 数量(10) | 材料(26) | 单重(14) | 备注(38) = 180 mm
        Lineweights: left & right outer borders & header divider = thick 0.50 mm; top cap & interior = thin 0.25 mm!
        """
        tx0, _, tx1, ty1 = tb_box
        assert abs((tx1 - tx0) - 180.0) < 0.1
        if mode == "7col":
            col_w = [8.0, 42.0, 42.0, 10.0, 26.0, 14.0, 38.0]
            headers = ["序号", "代号", "名称", "数量", "材料", "单重", "备注"]
        else:
            col_w = [10.0, 40.0, 48.0, 10.0, 28.0, 44.0]
            headers = ["序号", "代号", "名称", "数量", "材料", "备注"]
        xs = [tx0]
        for w in col_w:
            xs.append(xs[-1] + w)
        thick = "11_图框与标题栏_粗"
        thin = "12_图框与标题栏_细"

        total_h = header_h + len(rows) * row_h
        y_top = ty1 + total_h

        self.line((tx0, ty1), (tx0, y_top), thick)
        self.line((tx1, ty1), (tx1, y_top), thick)
        self.line((tx0, y_top), (tx1, y_top), thin)
        self.line((tx0, ty1 + header_h), (tx1, ty1 + header_h), thick)

        for x in xs[1:-1]:
            self.line((x, ty1), (x, y_top), thin)

        hy = ty1 + header_h / 2.0
        for i, htxt in enumerate(headers):
            cx = (xs[i] + xs[i + 1]) / 2.0
            self.mtext(htxt, (cx, hy), height=3.5, attach=5, layer="10_文字与技术要求")

        for idx, row in enumerate(rows):
            y0 = ty1 + header_h + idx * row_h
            y1 = y0 + row_h
            if idx < len(rows) - 1:
                self.line((tx0, y1), (tx1, y1), thin)
            cy = (y0 + y1) / 2.0
            for ci, val in enumerate(row):
                s = str(val)
                cx = (xs[ci] + xs[ci + 1]) / 2.0
                has_cn = any("\u4e00" <= ch <= "\u9fff" for ch in s)
                max_chars = int(col_w[ci] / 2.2)
                th = 3.5 if (has_cn or len(s) <= max_chars) else 2.5
                self.mtext(s, (cx, cy), height=th, attach=5, layer="10_文字与技术要求")
        return (tx0, ty1, tx1, y_top)

    def _draw_dot(self, pt, r: float = 0.75, layer: str = "13_装配序号"):
        self._set_layer(layer)
        cx, cy = pt
        pts = [(cx + r * math.cos(2 * math.pi * k / 8), cy + r * math.sin(2 * math.pi * k / 8)) for k in range(8)]
        for k in range(0, 8, 2):
            # DXF SOLID traverses corners 0, 1, 3, 2. Keep each sector convex.
            self.ms.AddSolid(P(cx, cy), P(*pts[k]), P(*pts[(k + 2) % 8]), P(*pts[(k + 1) % 8]))
            self._entity_count += 1
        self.circle(pt, r, layer)

    def item_leader_gb4458(self, item_no: int, anchor_pt, shelf_pt, shelf_dir: int = 1,
                           dot: bool = True, shelf_len: float = 10.0, text_h: float = 5.0):
        """Draw GB/T 4458.2-2003 assembly item number on thin horizontal shelf with filled dot (or arrow for thin parts).
        text_h MUST be 1-2 GB font grades larger than dimension text (e.g. 5.0 or 7.0 mm vs 3.5 mm dims).
        """
        ly = "13_装配序号"
        self.line(anchor_pt, shelf_pt, ly)
        if dot:
            self._draw_dot(anchor_pt, r=0.75, layer=ly)
        else:
            self._arrow(anchor_pt, (shelf_pt[0] - anchor_pt[0], shelf_pt[1] - anchor_pt[1]), layer=ly)
        p_end = (shelf_pt[0] + shelf_dir * shelf_len, shelf_pt[1])
        self.line(shelf_pt, p_end, ly)
        tx = (shelf_pt[0] + p_end[0]) / 2.0
        ty = shelf_pt[1] + text_h * 0.68
        self.mtext(str(item_no), (tx, ty), height=text_h, attach=5, layer=ly)
        return (anchor_pt, shelf_pt, p_end)

    def item_leader_common_gb4458(self, item_nos: list[int], anchor_pt, shelf_pt, shelf_dir: int = 1,
                                  dot: bool = True, shelf_len: float = 10.0, text_h: float = 5.0,
                                  row_gap: float | None = None, stack_up: bool = True):
        """Draw GB/T 4458.2-2003 common leader (公共指引线) for fastener groups (e.g. bolt + washer + nut)."""
        ly = "13_装配序号"
        gap = (text_h * 1.55) if row_gap is None else float(row_gap)
        sgn = 1.0 if stack_up else -1.0
        self.line(anchor_pt, shelf_pt, ly)
        if dot:
            self._draw_dot(anchor_pt, r=0.75, layer=ly)
        else:
            self._arrow(anchor_pt, (shelf_pt[0] - anchor_pt[0], shelf_pt[1] - anchor_pt[1]), layer=ly)
        # Vertical spine connecting stacked shelves
        if len(item_nos) > 1:
            y_last = shelf_pt[1] + sgn * gap * (len(item_nos) - 1)
            self.line(shelf_pt, (shelf_pt[0], y_last), ly)
        for idx, num in enumerate(item_nos):
            sy = shelf_pt[1] + sgn * gap * idx
            p0 = (shelf_pt[0], sy)
            p1 = (shelf_pt[0] + shelf_dir * shelf_len, sy)
            self.line(p0, p1, ly)
            tx = (p0[0] + p1[0]) / 2.0
            ty = sy + text_h * 0.68
            self.mtext(str(num), (tx, ty), height=text_h, attach=5, layer=ly)
        return (anchor_pt, shelf_pt)

    # -------- Save DWG, DXF Readback & 1:1 Monochrome PDF Plot --------

    def save_and_plot(
        self,
        dwg_path: str | Path,
        pdf_path: str | Path,
        dxf_path: str | Path | None = None,
        dwg_version: int = 64,
        *, overwrite: bool = True,
    ):
        """Save DWG (60=AutoCAD 2013, 64=AutoCAD 2018), optional DXF, and 1:1 monochrome PDF.

        Accepts ``str`` or ``Path`` for all paths and automatically restores the original global
        AutoCAD ``PDFSHX`` variable before closing the document.
        """
        fonts.verify_document(self)
        dwg_path = Path(dwg_path)
        pdf_path = Path(pdf_path)
        dxf_path = Path(dxf_path) if dxf_path is not None else None
        dwg_path.parent.mkdir(parents=True, exist_ok=True)
        pdf_path.parent.mkdir(parents=True, exist_ok=True)
        if not overwrite and any(p is not None and p.exists() for p in (dwg_path,pdf_path,dxf_path)):
            raise FileExistsError("refusing to replace an existing drawing")
        if overwrite and dwg_path.exists():
            dwg_path.unlink()
        if overwrite and pdf_path.exists():
            pdf_path.unlink()

        doc = self.doc
        try:
            doc.Regen(1)

            layout = doc.ModelSpace.Layout
            layout.RefreshPlotDeviceInfo()
            layout.ConfigName = "DWG To PDF.pc3"
            media_names = set(layout.GetCanonicalMediaNames())
            target_media = self.spec["media"]
            plot_rot = 0
            if target_media not in media_names:
                alt = self.spec.get("alt_media")
                if alt and alt in media_names:
                    target_media = alt
                    plot_rot = 1
            layout.CanonicalMediaName = target_media
            layout.StyleSheet = "monochrome.ctb"
            layout.PlotWithPlotStyles = True
            layout.PlotWithLineweights = True
            layout.PlotRotation = plot_rot
            layout.SetWindowToPlot(P2([(0.0, 0.0)]), P2([(self.spec["w"], self.spec["h"])]))
            layout.PlotType = 4
            layout.CenterPlot = True
            layout.UseStandardScale = True
            layout.StandardScale = 16  # 1:1

            old_bg = doc.GetVariable("BACKGROUNDPLOT")
            try:
                doc.SetVariable("BACKGROUNDPLOT", 0)
                ok = doc.Plot.PlotToFile(str(pdf_path), "DWG To PDF.pc3")
                assert ok, f"PlotToFile failed for {pdf_path}"
            finally:
                doc.SetVariable("BACKGROUNDPLOT", old_bg)

            doc.SaveAs(str(dwg_path), dwg_version)
            if dxf_path is not None:
                dxf_path.parent.mkdir(parents=True, exist_ok=True)
                if overwrite and dxf_path.exists():
                    dxf_path.unlink()
                doc.SaveAs(str(dxf_path), 65)
        finally:
            self.restore_pdfshx()

        doc.Close(False)
        self._closed = True
        assert dwg_path.is_file() and pdf_path.is_file()
